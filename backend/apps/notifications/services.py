"""Notifications internes et outbox (cahier, chapitre 9).

La notification interne est créée dans la transaction de l'action. Les envois externes (e-mail, push) passent
par l'outbox et partent ensuite, hors transaction.
"""

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from common.errors import NotFound, ValidationFailed

from . import emails, push
from .models import DeviceToken, Notification, NotificationDelivery, NotificationPreference, OutboxEvent

logger = logging.getLogger(__name__)


def notify(user, kind, *, dedup_key, obj=None, organization_id=None, payload=None):
    """Crée une notification interne, une seule fois par clé de déduplication."""
    if user is None or not user.is_active:
        return None
    notification, created = Notification.objects.get_or_create(
        dedup_key=f"{dedup_key}:u{user.pk}",
        defaults={
            "user": user,
            "kind": kind,
            "organization_id": organization_id or getattr(obj, "organization_id", None),
            "object_type": obj._meta.db_table if obj is not None else "",
            "object_id": obj.pk if obj is not None else None,
            "payload": payload or {},
        },
    )
    if created:
        # Push et e-mail partent ensuite par l'outbox, hors de la transaction de l'action (9.2).
        OutboxEvent.objects.create(
            type="notification",
            payload={"notification_id": str(notification.pk)},
            next_attempt_at=timezone.now(),
            dedup_key=f"notification:{notification.pk}",
        )
    return notification


def notify_many(users, kind, **kwargs):
    seen = set()
    for user in users:
        if user is not None and user.pk not in seen:
            seen.add(user.pk)
            notify(user, kind, **kwargs)


def queue_email(*, to, template, context, dedup_key=None):
    return OutboxEvent.objects.create(
        type="email",
        payload={"to": to, "template": template, "context": context},
        next_attempt_at=timezone.now(),
        dedup_key=dedup_key,
    )


def _send_email(payload):
    subject, body = emails.render(payload["template"], payload["context"])
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [payload["to"]])


class Deferred(Exception):
    """L'envoi doit attendre (plage silencieuse) : ce n'est pas un échec et ne compte pas comme tentative."""

    def __init__(self, until):
        self.until = until


# --- Préférences, plage silencieuse, appareils ---------------------------------------------------------------

CATEGORIES = ("assignments", "missions", "events", "reminders", "system")
CHANNELS = ("push", "email")
DEFAULT_CHANNELS = ["push"]  # canaux par défaut du tableau 9.1 ; la notification interne existe toujours
QUIET = "all"


def category_of(kind: str) -> str:
    prefix = kind.split(".")[0]
    return {"assignment": "assignments", "mission": "missions", "event": "events", "reminder": "reminders"}.get(
        prefix, "system"
    )


def get_preferences(user) -> dict:
    rows = {row.category: row for row in NotificationPreference.objects.filter(user=user)}
    quiet = rows.get(QUIET)
    return {
        "quiet_start": quiet.quiet_start if quiet else None,
        "quiet_end": quiet.quiet_end if quiet else None,
        "categories": [
            {"category": c, "channels": rows[c].channels if c in rows else list(DEFAULT_CHANNELS)} for c in CATEGORIES
        ],
    }


@transaction.atomic
def update_preferences(user, data: dict) -> dict:
    from apps.audit import services as audit

    if "quiet_start" in data or "quiet_end" in data:
        start, end = data.get("quiet_start"), data.get("quiet_end")
        if (start is None) != (end is None) or (start is not None and start == end):
            raise ValidationFailed(fields={"quiet_start": ["Indiquez un début et une fin différents, ou aucun."]})
        NotificationPreference.objects.update_or_create(
            user=user, category=QUIET, defaults={"quiet_start": start, "quiet_end": end}
        )
    for item in data.get("categories", []):
        NotificationPreference.objects.update_or_create(
            user=user, category=item["category"], defaults={"channels": sorted(set(item["channels"]))}
        )
    audit.record(user, "user.preferences_update", user)
    return get_preferences(user)


def quiet_until(user, now=None):
    """Fin de la plage silencieuse en cours pour l'utilisateur, ou None s'il n'y en a pas."""
    row = NotificationPreference.objects.filter(user=user, category=QUIET).first()
    if row is None or row.quiet_start is None or row.quiet_end is None:
        return None
    zone = ZoneInfo(user.timezone)
    local = (now or timezone.now()).astimezone(zone)
    start, end, current = row.quiet_start, row.quiet_end, local.time()
    inside = start <= current < end if start < end else (current >= start or current < end)
    if not inside:
        return None
    day = local.date() + timedelta(days=1) if start > end and current >= start else local.date()
    return datetime.combine(day, end, tzinfo=zone)


@transaction.atomic
def register_device(user, platform: str, token: str):
    """Un jeton n'appartient qu'à un compte : il suit la dernière personne connectée sur l'appareil."""
    device, _ = DeviceToken.objects.update_or_create(
        token=token, defaults={"user": user, "platform": platform, "active": True, "last_seen_at": timezone.now()}
    )
    return device


def remove_device(user, device_id):
    deleted, _ = DeviceToken.objects.filter(pk=device_id, user=user).delete()
    if not deleted:
        raise NotFound()


# --- Envoi externe d'une notification ------------------------------------------------------------------------


def _deliver(payload):
    """Envoie une notification sur les canaux choisis par son destinataire. Rejouable : un canal déjà servi
    n'est pas servi deux fois."""
    notification = Notification.objects.filter(pk=payload["notification_id"]).select_related("user").first()
    if notification is None or not notification.user.is_active:
        return
    user = notification.user
    row = NotificationPreference.objects.filter(user=user, category=category_of(notification.kind)).first()
    channels = row.channels if row else DEFAULT_CHANNELS
    text = push.text_for(notification.kind)
    provider = push.get_push()

    if "push" in channels and provider.enabled:
        devices = list(
            DeviceToken.objects.filter(user=user, active=True).exclude(
                pk__in=notification.deliveries.filter(channel="push").exclude(status="queued").values("device_id")
            )
        )
        # Plage silencieuse : le push attend la fin de la plage, sauf pour un rappel que l'utilisateur a
        # lui-même programmé (9.2).
        if devices and notification.kind != "reminder.due" and (until := quiet_until(user)):
            raise Deferred(until)
        if devices:
            data = {"notification_id": str(notification.pk), "kind": notification.kind}
            results = provider.send([{"to": d.token, "title": push.TITLE, "body": text, "data": data} for d in devices])
            for device, result in zip(devices, results, strict=True):
                NotificationDelivery.objects.update_or_create(
                    notification=notification, channel="push", device=device,
                    defaults={
                        "status": "sent" if result["ok"] else "failed", "attempts": 1,
                        "provider_ref": result.get("id", ""), "last_error": result.get("error", "")[:200],
                    },
                )  # fmt: skip
                if result.get("error") == "DeviceNotRegistered":
                    DeviceToken.objects.filter(pk=device.pk).update(active=False)

    if "email" in channels and not notification.deliveries.filter(channel="email", status="sent").exists():
        subject, body = emails.render("notification", {"text": text, "url": f"{settings.WEB_ORIGIN}/notifications"})
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email])
        NotificationDelivery.objects.update_or_create(
            notification=notification, channel="email", device=None, defaults={"status": "sent", "attempts": 1}
        )


def check_push_receipts() -> int:
    """Traite les reçus du fournisseur push et désactive les jetons invalides. Rejouable."""
    provider = push.get_push()
    if not provider.enabled:
        return 0
    pending = list(
        NotificationDelivery.objects.filter(channel="push", status="sent")
        .exclude(provider_ref="")
        .filter(updated_at__lte=timezone.now() - timedelta(minutes=1))
        .select_related("device")[:300]
    )
    if not pending:
        return 0
    receipts = provider.receipts([d.provider_ref for d in pending])
    handled = 0
    for delivery in pending:
        receipt = receipts.get(delivery.provider_ref)
        if receipt is None:
            # Les reçus sont conservés environ un jour chez le fournisseur : au-delà, l'issue reste inconnue.
            if delivery.updated_at < timezone.now() - timedelta(days=1):
                delivery.status, delivery.last_error = "failed", "receipt_missing"
                delivery.save(update_fields=["status", "last_error", "updated_at"])
            continue
        delivery.status = "delivered" if receipt["ok"] else "failed"
        delivery.last_error = receipt.get("error", "")[:200]
        delivery.save(update_fields=["status", "last_error", "updated_at"])
        if receipt.get("error") == "DeviceNotRegistered" and delivery.device_id:
            DeviceToken.objects.filter(pk=delivery.device_id).update(active=False)
        handled += 1
    return handled


HANDLERS = {"email": _send_email, "notification": _deliver}


def dispatch_outbox(limit=100) -> int:
    """Publie les événements en attente. Rejouable : chaque événement est réservé sous verrou SKIP LOCKED
    dans une transaction courte, puis envoyé hors transaction."""
    backoff = settings.NYSAS["OUTBOX_BACKOFF_MINUTES"]
    now = timezone.now()
    with transaction.atomic():
        claimed = list(
            OutboxEvent.objects.select_for_update(skip_locked=True)
            .filter(state=OutboxEvent.State.PENDING, next_attempt_at__lte=now)
            .order_by("next_attempt_at")[:limit]
        )
        for event in claimed:
            event.attempts += 1
            # La prochaine tentative sert aussi de bail : un worker tombé en panne est relayé après ce délai.
            event.next_attempt_at = now + timedelta(minutes=backoff[min(event.attempts, len(backoff)) - 1])
            event.save(update_fields=["attempts", "next_attempt_at", "updated_at"])
    done = 0
    for event in claimed:
        try:
            HANDLERS[event.type](event.payload)
        except Deferred as wait:
            event.attempts -= 1
            event.next_attempt_at = wait.until
            event.save(update_fields=["attempts", "next_attempt_at", "updated_at"])
        except Exception as exc:  # noqa: BLE001 - toute panne d'un fournisseur doit mener à une nouvelle tentative
            event.last_error = type(exc).__name__
            if event.attempts >= len(backoff):
                event.state = OutboxEvent.State.FAILED
                event.payload = {}
                logger.error("outbox event failed permanently", extra={"outbox_id": str(event.pk)})
            event.save(update_fields=["last_error", "state", "payload", "updated_at"])
        else:
            # La charge est vidée après l'envoi : elle peut contenir un lien à usage unique.
            event.state, event.payload, event.last_error = OutboxEvent.State.DONE, {}, ""
            event.save(update_fields=["state", "payload", "last_error", "updated_at"])
            done += 1
    return done


def _visible(user):
    """Les notifications d'une organisation disparaissent avec le membership : un membre révoqué ne les lit plus."""
    from apps.organizations.access import organization_ids

    return Notification.objects.filter(user=user).filter(
        Q(organization_id__isnull=True) | Q(organization_id__in=organization_ids(user))
    )


def list_notifications(user, unread_only=False):
    qs = _visible(user)
    return qs.filter(read_at__isnull=True) if unread_only else qs


def mark_read(user, notification_id):
    """Ouvrir une notification ne vaut pas réponse : seul read_at change."""
    notification = _visible(user).filter(pk=notification_id).first()
    if notification is None:
        raise NotFound()
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at", "updated_at"])
    return notification
