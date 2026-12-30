"""Notifications internes et outbox (cahier, chapitre 9).

La notification interne est créée dans la transaction de l'action. Les envois externes (e-mail, push) passent
par l'outbox et partent ensuite, hors transaction.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from common.errors import NotFound

from . import emails
from .models import Notification, OutboxEvent

logger = logging.getLogger(__name__)


def notify(user, kind, *, dedup_key, obj=None, organization_id=None, payload=None):
    """Crée une notification interne, une seule fois par clé de déduplication."""
    if user is None or not user.is_active:
        return None
    notification, _ = Notification.objects.get_or_create(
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


HANDLERS = {"email": _send_email}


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
