"""Droits des personnes (cahier 11.3, US-17) : export, clôture et effacement du compte, durées de conservation.

Clôture puis effacement : à la demande de suppression le compte est fermé aussitôt (sessions et accès coupés),
un export reste retirable 30 jours, puis les données personnelles sont effacées ou anonymisées. Les missions et
commentaires restent à l'organisation, attribués à « Utilisateur supprimé ».
"""

import json
import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import PasswordResetToken, User
from apps.accounts.services import hash_token, new_token
from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.files.storage import get_storage
from apps.notifications import services as notifications
from apps.organizations.models import Invitation, Membership, TeamMember, Tenant
from apps.organizations.signals import membership_revoked
from common.errors import NotFound, RateLimited, TenantOwner, ValidationFailed

from . import export
from .models import DataRequest

logger = logging.getLogger(__name__)
T, S = DataRequest.Type, DataRequest.Status


def _conf(name):
    return settings.NYSAS[name]


# --- Export --------------------------------------------------------------------------------------------------


@transaction.atomic
def request_export(user):
    """Demande d'export : l'archive est construite hors requête et le lien part par e-mail (202)."""
    pending = DataRequest.objects.filter(user=user, type=T.EXPORT, status=S.PENDING).first()
    if pending:
        return pending  # une demande est déjà en cours : rejouable
    key = f"export-rate:{user.pk}:{timezone.now():%Y%m%d}"
    cache.add(key, 0, 86400)
    if cache.incr(key) > _conf("EXPORTS_PER_DAY"):
        raise RateLimited("Trop de demandes d'export aujourd'hui. Réessayez demain.")
    return _schedule_export(user, link_days=_conf("EXPORT_LINK_DAYS"), template="export_ready")


def _schedule_export(user, *, link_days, template):
    request = DataRequest.objects.create(user=user, type=T.EXPORT, due_at=timezone.now() + timedelta(days=30))
    audit.record(user, "user.export_request", user)
    from .tasks import build_export

    transaction.on_commit(lambda: build_export.delay(str(request.pk), link_days, template))
    return request


def build_export(request_id, link_days=None, template="export_ready") -> str:
    """Construit l'archive et envoie le lien. Rejouable : une demande déjà servie n'est pas refaite."""
    request = DataRequest.objects.filter(pk=request_id, type=T.EXPORT, status=S.PENDING).select_related("user").first()
    if request is None:
        return "skipped"
    user = request.user
    if user.status == User.Status.DELETED:
        DataRequest.objects.filter(pk=request.pk).update(status=S.FAILED, completed_at=timezone.now())
        return "skipped"
    days = link_days or _conf("EXPORT_LINK_DAYS")
    try:
        data = json.dumps(export.collect(user), ensure_ascii=False, indent=2).encode()
    except Exception:
        # La demande ne reste pas bloquée « en cours » : la personne peut en refaire une.
        DataRequest.objects.filter(pk=request.pk).update(status=S.FAILED, completed_at=timezone.now())
        raise
    key = f"exports/{user.pk}/{uuid.uuid4()}.json"
    get_storage().put(key, data, "application/json")  # hors transaction : appel au stockage
    raw, hashed = new_token()
    with transaction.atomic():
        updated = DataRequest.objects.filter(pk=request.pk, status=S.PENDING).update(
            status=S.DONE, completed_at=timezone.now(), storage_key=key, token_hash=hashed,
            expires_at=timezone.now() + timedelta(days=days), updated_at=timezone.now(),
        )  # fmt: skip
        if updated:
            notifications.queue_email(
                to=user.email, template=template,
                context={"url": f"{settings.WEB_ORIGIN}/export/{raw}", "days": days},
                dedup_key=f"export:{request.pk}",
            )  # fmt: skip
    if not updated:
        get_storage().delete(key)
        return "skipped"
    return "done"


def export_download(token: str) -> dict:
    """Le lien reçu par e-mail donne une URL signée de 5 minutes. Le jeton seul fait foi : un compte clôturé
    ne peut plus se connecter mais doit pouvoir retirer son export pendant 30 jours."""
    request = (
        DataRequest.objects.filter(
            token_hash=hash_token(token), type=T.EXPORT, status=S.DONE, expires_at__gt=timezone.now()
        )
        .exclude(storage_key="")
        .select_related("user")
        .first()
    )
    if request is None:
        raise NotFound("Ce lien n'est plus valable.")
    ttl = _conf("FILE_DOWNLOAD_URL_SECONDS")
    audit.record(request.user, "user.export_download", request.user)
    return {
        "url": get_storage().download_url(request.storage_key, "nysas-export.json", ttl),
        "expires_at": timezone.now() + timedelta(seconds=ttl),
    }


# --- Clôture du compte ---------------------------------------------------------------------------------------


@transaction.atomic
def close_account(user, password: str):
    """Suppression demandée par la personne : le compte est fermé tout de suite, effacé à l'échéance."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    from apps.agenda.models import Reminder
    from apps.notifications.models import DeviceToken

    user = User.objects.select_for_update().get(pk=user.pk)
    if not user.check_password(password):
        raise ValidationFailed(fields={"password": ["Mot de passe incorrect."]})
    if Tenant.objects.filter(owner=user, status="active").exists():
        raise TenantOwner()
    for membership in Membership.objects.filter(user=user, status=Membership.Status.ACTIVE):
        membership.status = Membership.Status.REVOKED
        membership.save(update_fields=["status", "updated_at"])
        audit.record(user, "member.leave", membership)
        membership_revoked.send(sender=Membership, membership=membership, actor=user)
    now = timezone.now()
    user.status, user.deleted_at = User.Status.DISABLED, now
    user.save(update_fields=["status", "deleted_at", "updated_at"])
    for token in OutstandingToken.objects.filter(user_id=user.pk):
        BlacklistedToken.objects.get_or_create(token=token)
    DeviceToken.objects.filter(user=user).delete()
    Reminder.objects.filter(user=user, status=Reminder.Status.SCHEDULED).update(
        status=Reminder.Status.CANCELLED, updated_at=now
    )
    days = _conf("ACCOUNT_ERASURE_DAYS")
    DataRequest.objects.filter(user=user, type=T.EXPORT, status=S.PENDING).update(status=S.FAILED, completed_at=now)
    request = DataRequest.objects.create(user=user, type=T.ERASURE, due_at=now + timedelta(days=days))
    audit.record(user, "user.close", user, changes={"erasure_due_at": request.due_at.isoformat()})
    _schedule_export(user, link_days=days, template="account_closed")
    return request


# --- Effacement ----------------------------------------------------------------------------------------------


def erase_account(user_id) -> str:
    """Efface ou anonymise les données personnelles d'un compte clôturé. Rejouable."""
    from django_otp.plugins.otp_static.models import StaticDevice
    from django_otp.plugins.otp_totp.models import TOTPDevice
    from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

    from apps.agenda.models import Availability, Event, Reminder
    from apps.assistant.models import ActionApproval, ActionRequest, AssistantProfile, AutonomyRule, Conversation
    from apps.notifications.models import DeviceToken, Notification, NotificationPreference
    from apps.organizations.models import Contact

    with transaction.atomic():
        user = User.objects.select_for_update().filter(pk=user_id).first()
        if user is None or user.status == User.Status.DELETED:
            return "skipped"
        if user.status == User.Status.ACTIVE:
            raise ValueError("un compte actif n'est pas effacé : il doit d'abord être clôturé")
        email, name = user.email, user.full_name
        export_keys = list(
            DataRequest.objects.filter(user=user).exclude(storage_key="").values_list("storage_key", flat=True)
        )
        # Ce qui n'appartient qu'à la personne est supprimé.
        for model in (TOTPDevice, StaticDevice, OutstandingToken):
            model.objects.filter(user_id=user.pk).delete()
        for model in (
            PasswordResetToken, DeviceToken, NotificationPreference, Notification, ActionApproval, ActionRequest,
            Conversation, AutonomyRule, AssistantProfile, Reminder,
        ):  # fmt: skip
            model.objects.filter(user=user).delete()
        Event.objects.filter(owner=user, organization__isnull=True).delete()  # agenda personnel
        Availability.objects.filter(membership__user=user).delete()
        TeamMember.objects.filter(membership__user=user).delete()
        Invitation.objects.filter(email__iexact=email).delete()
        Contact.objects.filter(user=user).update(user=None)
        # Le journal garde la trace des actions, sans les valeurs qui nomment la personne.
        scrub = AuditLog.objects.filter(changes__icontains=email)
        if name.strip():
            scrub = scrub | AuditLog.objects.filter(changes__icontains=name)
        scrub.update(changes={})
        DataRequest.objects.filter(user=user).update(storage_key="", token_hash=None, expires_at=None)
        # Le compte reste comme coquille vide : missions et commentaires s'affichent « Utilisateur supprimé ».
        user.email = f"deleted+{uuid.uuid4().hex}@invalid"
        user.full_name, user.locale, user.timezone = "", "fr-BE", "Europe/Brussels"
        user.mfa_enabled, user.is_platform_admin = False, False
        user.status = User.Status.DELETED
        user.set_unusable_password()
        user.save()
        DataRequest.objects.filter(user=user, type=T.ERASURE, status=S.PENDING).update(
            status=S.DONE, completed_at=timezone.now()
        )
        audit.record(None, "user.erase", user)
    storage = get_storage()
    for key in export_keys:
        storage.delete(key)
    return "erased"


# --- Conservation (11.3) -------------------------------------------------------------------------------------


def apply_retention(now=None) -> dict:
    """Tâche quotidienne : efface ce qui est arrivé à échéance. Rejouable."""
    from apps.assistant.models import Conversation
    from apps.files.models import File

    now = now or timezone.now()
    done = {}
    due = DataRequest.objects.filter(type=T.ERASURE, status=S.PENDING, due_at__lte=now).values_list(
        "user_id", flat=True
    )
    done["accounts"] = sum(erase_account(user_id) == "erased" for user_id in list(due))

    storage = get_storage()
    expired = DataRequest.objects.filter(type=T.EXPORT, expires_at__lte=now).exclude(storage_key="")
    for request in expired:
        storage.delete(request.storage_key)
    done["exports"] = expired.update(storage_key="", token_hash=None)

    done["conversations"] = Conversation.objects.filter(
        updated_at__lt=now - timedelta(days=_conf("CONVERSATION_RETENTION_DAYS"))
    ).delete()[0]
    # Seule suppression admise dans le journal, par ailleurs en ajout seul : la durée de conservation.
    done["audit"] = AuditLog.objects.filter(
        created_at__lt=now - timedelta(days=_conf("AUDIT_RETENTION_DAYS"))
    ).delete()[0]
    done["invitations"] = (
        Invitation.objects.exclude(status=Invitation.Status.ACCEPTED)
        .filter(expires_at__lt=now - timedelta(days=_conf("INVITATION_RETENTION_DAYS")))
        .delete()[0]
    )
    # Dépôts réservés mais jamais confirmés.
    stale = File.objects.filter(uploaded_at__isnull=True, created_at__lt=now - timedelta(days=1))
    for file in stale:
        storage.delete(file.storage_key)
    done["uploads"] = stale.delete()[0]
    logger.info("retention applied", extra=done)
    return done
