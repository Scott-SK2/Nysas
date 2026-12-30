from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import F, Q

from apps.organizations.models import Contact, Membership, Organization
from common.models import BaseModel
from common.time import validate_timezone


class Event(BaseModel):
    class Visibility(models.TextChoices):
        PRIVATE = "private"
        ORGANIZATION = "organization"
        PARTICIPANTS = "participants"

    class Status(models.TextChoices):
        SCHEDULED = "scheduled"
        CANCELLED = "cancelled"

    # Vide = événement personnel.
    organization = models.ForeignKey(
        Organization, null=True, blank=True, on_delete=models.CASCADE, related_name="events"
    )
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="events")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    timezone = models.CharField(max_length=64, validators=[validate_timezone])
    location = models.CharField(max_length=300, blank=True)
    visibility = models.CharField(max_length=16, choices=Visibility.choices, default=Visibility.PRIVATE)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "event"
        constraints = [models.CheckConstraint(condition=Q(end_at__gt=F("start_at")), name="event_end_after_start")]
        indexes = [
            models.Index(fields=["organization", "start_at"], name="event_org_start_idx"),
            models.Index(fields=["owner", "start_at"], name="event_owner_start_idx"),
        ]


class EventParticipant(BaseModel):
    class Response(models.TextChoices):
        PENDING = "pending"
        ACCEPTED = "accepted"
        DECLINED = "declined"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="participants")
    membership = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    contact = models.ForeignKey(Contact, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    response = models.CharField(max_length=16, choices=Response.choices, default=Response.PENDING)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "event_participant"
        constraints = [
            models.CheckConstraint(
                condition=Q(membership__isnull=False, contact__isnull=True)
                | Q(membership__isnull=True, contact__isnull=False),
                name="event_participant_one_target",
            ),
            models.UniqueConstraint(fields=["event", "membership"], name="event_participant_membership_uniq"),
            models.UniqueConstraint(fields=["event", "contact"], name="event_participant_contact_uniq"),
        ]


class Availability(BaseModel):
    """Créneau déclaré, sans aucun détail."""

    class Kind(models.TextChoices):
        FREE = "free"
        BUSY = "busy"

    membership = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="availabilities")
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    kind = models.CharField(max_length=8, choices=Kind.choices)

    class Meta:
        db_table = "availability"
        constraints = [
            models.CheckConstraint(condition=Q(end_at__gt=F("start_at")), name="availability_end_after_start")
        ]
        indexes = [models.Index(fields=["membership", "start_at"], name="availability_member_start_idx")]


def default_channels():
    return ["internal", "push"]


class Reminder(BaseModel):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled"
        SENT = "sent"
        CANCELLED = "cancelled"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reminders")
    event = models.ForeignKey(Event, null=True, blank=True, on_delete=models.CASCADE, related_name="reminders")
    mission = models.ForeignKey(
        "missions.Mission", null=True, blank=True, on_delete=models.CASCADE, related_name="reminders"
    )
    text = models.CharField(max_length=300, blank=True)
    remind_at = models.DateTimeField()
    # Rappels relatifs à l'événement, recalculés quand il est déplacé : soit un décalage en minutes avant le
    # début, soit « la veille à telle heure locale ».
    offset_minutes = models.PositiveIntegerField(null=True, blank=True)
    day_before_time = models.TimeField(null=True, blank=True)
    channels = ArrayField(models.CharField(max_length=16), default=default_channels)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)

    class Meta:
        db_table = "reminder"
        constraints = [
            models.CheckConstraint(
                condition=Q(event__isnull=True) | Q(mission__isnull=True), name="reminder_single_object"
            ),
            models.CheckConstraint(
                condition=Q(event__isnull=False) | Q(mission__isnull=False) | ~Q(text=""),
                name="reminder_has_subject",
            ),
        ]
        indexes = [models.Index(fields=["status", "remind_at"], name="reminder_status_remind_idx")]


# Réponses qu'un participant peut donner lui-même.
PARTICIPANT_ANSWERS = [("accepted", "Accepted"), ("declined", "Declined")]
