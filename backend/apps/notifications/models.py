from django.conf import settings
from django.db import models

from common.models import BaseModel


class Notification(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    organization_id = models.UUIDField(null=True, blank=True)
    kind = models.CharField(max_length=64)
    object_type = models.CharField(max_length=64, blank=True)
    object_id = models.UUIDField(null=True, blank=True)
    # Charge minimale : identifiants et drapeaux, jamais de titre de mission, de nom de client ni de lieu.
    payload = models.JSONField(default=dict)
    read_at = models.DateTimeField(null=True, blank=True)
    dedup_key = models.CharField(max_length=200, unique=True)

    class Meta:
        db_table = "notification"
        indexes = [models.Index(fields=["user", "read_at", "created_at"], name="notification_user_idx")]


class OutboxEvent(BaseModel):
    class State(models.TextChoices):
        PENDING = "pending"
        DONE = "done"
        FAILED = "failed"

    type = models.CharField(max_length=32)
    payload = models.JSONField(default=dict)
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField()
    last_error = models.CharField(max_length=500, blank=True)
    dedup_key = models.CharField(max_length=200, unique=True, null=True, blank=True)

    class Meta:
        db_table = "outbox_event"
        indexes = [models.Index(fields=["state", "next_attempt_at"], name="outbox_state_next_idx")]


class NotificationPreference(BaseModel):
    """Canaux par catégorie. La ligne de catégorie « all » porte la plage silencieuse de l'utilisateur."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_preferences"
    )
    organization_id = models.UUIDField(null=True, blank=True)
    category = models.CharField(max_length=32)
    channels = models.JSONField(default=list)
    quiet_start = models.TimeField(null=True, blank=True)
    quiet_end = models.TimeField(null=True, blank=True)

    class Meta:
        db_table = "notification_preference"
        constraints = [
            models.UniqueConstraint(fields=["user", "category"], name="notification_preference_user_category_uniq")
        ]


class DeviceToken(BaseModel):
    class Platform(models.TextChoices):
        IOS = "ios"
        ANDROID = "android"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="device_tokens")
    platform = models.CharField(max_length=16, choices=Platform.choices)
    token = models.CharField(max_length=255, unique=True)
    active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField()

    class Meta:
        db_table = "device_token"


class NotificationDelivery(BaseModel):
    class Status(models.TextChoices):
        QUEUED = "queued"
        SENT = "sent"
        DELIVERED = "delivered"
        FAILED = "failed"

    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, related_name="deliveries")
    channel = models.CharField(max_length=16)
    device = models.ForeignKey(DeviceToken, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=200, blank=True)
    # Identifiant du reçu chez le fournisseur push, pour connaître l'issue réelle de l'envoi.
    provider_ref = models.CharField(max_length=100, blank=True)

    class Meta:
        db_table = "notification_delivery"
        constraints = [
            models.UniqueConstraint(
                fields=["notification", "channel", "device"], name="notification_delivery_uniq", nulls_distinct=False
            )
        ]
        indexes = [models.Index(fields=["status", "channel"], name="delivery_status_idx")]
