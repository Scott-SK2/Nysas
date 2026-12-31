from django.conf import settings
from django.db import models

from common.models import BaseModel


class ConsentRecord(BaseModel):
    """Consentement : objet, date, retrait (cahier 5.4)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="consents")
    subject = models.CharField(max_length=64)
    granted_at = models.DateTimeField()
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "consent_record"


class DataRequest(BaseModel):
    """Demande d'export ou d'effacement : type, état, échéance (cahier 5.4, 11.3)."""

    class Type(models.TextChoices):
        EXPORT = "export"
        ERASURE = "erasure"

    class Status(models.TextChoices):
        PENDING = "pending"
        DONE = "done"
        FAILED = "failed"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="data_requests")
    type = models.CharField(max_length=16, choices=Type.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    due_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    # Export : archive dans le stockage privé, retirée par un lien à jeton haché et à durée limitée.
    storage_key = models.CharField(max_length=200, blank=True)
    token_hash = models.CharField(max_length=64, null=True, blank=True, unique=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "data_request"
        indexes = [models.Index(fields=["type", "status", "due_at"], name="data_request_due_idx")]
