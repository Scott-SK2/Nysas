from django.conf import settings
from django.db import models

from common.models import BaseModel


class AuditLog(BaseModel):
    """Journal en ajout seul : aucune route ni service ne modifie ou ne supprime une entrée."""

    class Via(models.TextChoices):
        UI = "ui"
        ASSISTANT = "assistant"
        SYSTEM = "system"

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    via = models.CharField(max_length=16, choices=Via.choices, default=Via.UI)
    organization_id = models.UUIDField(null=True, db_index=True)
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=64)
    object_id = models.UUIDField(null=True)
    changes = models.JSONField(default=dict)
    correlation_id = models.CharField(max_length=36)

    class Meta:
        db_table = "audit_log"
        indexes = [
            models.Index(fields=["organization_id", "-created_at"], name="audit_org_created_idx"),
            models.Index(fields=["object_type", "object_id", "created_at"], name="audit_object_idx"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError("audit_log est en ajout seul.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("audit_log est en ajout seul.")
