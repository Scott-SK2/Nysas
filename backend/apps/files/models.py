from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.organizations.models import Organization
from common.models import BaseModel


class File(BaseModel):
    class Scan(models.TextChoices):
        PENDING = "pending"
        CLEAN = "clean"
        REJECTED = "rejected"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="files")
    uploader = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    storage_key = models.CharField(max_length=200, unique=True)
    name = models.CharField(max_length=200)
    mime = models.CharField(max_length=120)
    size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64, blank=True)
    scan_status = models.CharField(max_length=16, choices=Scan.choices, default=Scan.PENDING)
    # Vide tant que le dépôt n'est pas confirmé : le fichier n'est alors visible de personne d'autre.
    uploaded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "file"


class Attachment(BaseModel):
    """Rattache un fichier à une mission, un événement ou un commentaire : un seul des trois."""

    file = models.OneToOneField(File, on_delete=models.CASCADE, related_name="attachment")
    mission = models.ForeignKey("missions.Mission", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    event = models.ForeignKey("agenda.Event", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    comment = models.ForeignKey("missions.Comment", null=True, blank=True, on_delete=models.CASCADE, related_name="+")

    class Meta:
        db_table = "attachment"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(mission__isnull=False, event__isnull=True, comment__isnull=True)
                    | Q(mission__isnull=True, event__isnull=False, comment__isnull=True)
                    | Q(mission__isnull=True, event__isnull=True, comment__isnull=False)
                ),
                name="attachment_single_target",
            )
        ]
