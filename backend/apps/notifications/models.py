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
