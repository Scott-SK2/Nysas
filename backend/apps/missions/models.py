from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.agenda.models import Event
from apps.organizations.models import Membership, Organization, Team
from common.models import BaseModel


class Project(BaseModel):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="projects")
    name = models.CharField(max_length=200)
    lead_membership = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=16, default="active")
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "project"


class State(models.TextChoices):
    DRAFT = "draft"
    AWAITING_RESPONSE = "awaiting_response"
    CONFIRMED = "confirmed"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    IN_REVIEW = "in_review"
    DONE = "done"
    CANCELLED = "cancelled"


STATES_WITH_LEAD = [State.CONFIRMED, State.IN_PROGRESS, State.BLOCKED, State.IN_REVIEW, State.DONE]
CLOSED_STATES = [State.DONE, State.CANCELLED]


class Mission(BaseModel):
    class Priority(models.TextChoices):
        LOW = "low"
        NORMAL = "normal"
        HIGH = "high"
        URGENT = "urgent"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="missions")
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.SET_NULL, related_name="missions")
    event = models.ForeignKey(Event, null=True, blank=True, on_delete=models.SET_NULL, related_name="missions")
    title = models.CharField(max_length=200)
    brief = models.TextField(blank=True)
    location = models.CharField(max_length=300, blank=True)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    validator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    lead_membership = models.ForeignKey(
        Membership, null=True, blank=True, on_delete=models.PROTECT, related_name="led_missions"
    )
    due_at = models.DateTimeField(null=True, blank=True)
    response_due_at = models.DateTimeField(null=True, blank=True)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.NORMAL)
    deliverables = models.TextField(blank=True)
    state = models.CharField(max_length=20, choices=State.choices, default=State.DRAFT)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "mission"
        constraints = [
            models.CheckConstraint(
                condition=~Q(state__in=STATES_WITH_LEAD) | Q(lead_membership__isnull=False),
                name="mission_lead_required_once_confirmed",
            )
        ]
        indexes = [models.Index(fields=["organization", "state", "due_at"], name="mission_org_state_due_idx")]


class MissionAssignment(BaseModel):
    class Response(models.TextChoices):
        PENDING = "pending"
        ACCEPTED = "accepted"
        DECLINED = "declined"
        CLARIFICATION = "clarification"
        EXPIRED = "expired"
        RECONFIRM = "reconfirm"

    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name="assignments")
    membership = models.ForeignKey(
        Membership, null=True, blank=True, on_delete=models.PROTECT, related_name="assignments"
    )
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=models.PROTECT, related_name="assignments")
    is_lead_target = models.BooleanField(default=False)
    response = models.CharField(max_length=16, choices=Response.choices, default=Response.PENDING)
    response_reason = models.CharField(max_length=500, blank=True)
    responded_by = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    responded_at = models.DateTimeField(null=True, blank=True)
    nudged_at = models.DateTimeField(null=True, blank=True)
    # Envoi de la demande et échéance de réponse en cours ; remis à zéro après un changement important (6.3).
    sent_at = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "mission_assignment"
        constraints = [
            models.CheckConstraint(
                condition=Q(membership__isnull=False, team__isnull=True)
                | Q(membership__isnull=True, team__isnull=False),
                name="mission_assignment_one_target",
            ),
            models.UniqueConstraint(
                fields=["mission"],
                condition=Q(is_lead_target=True, removed_at__isnull=True),
                name="mission_assignment_single_lead_target",
            ),
        ]
        indexes = [
            models.Index(fields=["membership", "response"], name="assignment_member_resp_idx"),
            models.Index(fields=["team", "response"], name="assignment_team_resp_idx"),
        ]


class TaskItem(BaseModel):
    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=200)
    assignee = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    done = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "task_item"
        ordering = ["position", "created_at"]


class Comment(BaseModel):
    class Kind(models.TextChoices):
        COMMENT = "comment"
        CLARIFICATION = "clarification"
        ANSWER = "answer"

    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    body = models.TextField()
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.COMMENT)

    class Meta:
        db_table = "comment"
        indexes = [models.Index(fields=["mission", "created_at"], name="comment_mission_created_idx")]


# Réponses qu'une personne affectée peut donner elle-même (expired et reconfirm sont posées par le système).
ASSIGNMENT_ANSWERS = [("accepted", "Accepted"), ("declined", "Declined"), ("clarification", "Clarification")]
COMMENT_KINDS_WRITABLE = [("comment", "Comment"), ("answer", "Answer")]
