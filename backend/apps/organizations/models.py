from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q

from common.models import BaseModel
from common.time import validate_timezone


class Role(models.TextChoices):
    OWNER = "owner"
    ORG_ADMIN = "org_admin"
    TEAM_LEAD = "team_lead"
    MEMBER = "member"
    EXTERNAL = "external"


class Tenant(BaseModel):
    name = models.CharField(max_length=200)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_tenants")
    status = models.CharField(max_length=16, default="active")

    class Meta:
        db_table = "tenant"


class Organization(BaseModel):
    class Type(models.TextChoices):
        ASBL = "asbl"
        COMPANY = "company"
        PROJECT = "project"
        OTHER = "other"

    class Status(models.TextChoices):
        ACTIVE = "active"
        ARCHIVED = "archived"

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="organizations")
    name = models.CharField(max_length=200)
    type = models.CharField(max_length=16, choices=Type.choices, default=Type.OTHER)
    logo_file_id = models.UUIDField(null=True, blank=True)
    timezone = models.CharField(max_length=64, default="Europe/Brussels", validators=[validate_timezone])
    contact = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    # Plafond d'autonomie de l'assistant dans l'organisation ; le plus strict du réglage utilisateur et de
    # celui-ci s'applique (8.4).
    assistant_max_autonomy_level = models.PositiveSmallIntegerField(default=1)

    class Meta:
        db_table = "organization"
        constraints = [
            models.CheckConstraint(
                condition=Q(assistant_max_autonomy_level__in=(1, 2)), name="organization_autonomy_1_or_2"
            )
        ]


class Membership(BaseModel):
    class Status(models.TextChoices):
        ACTIVE = "active"
        REVOKED = "revoked"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=16, choices=Role.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "membership"
        constraints = [models.UniqueConstraint(fields=["organization", "user"], name="membership_org_user_uniq")]
        indexes = [models.Index(fields=["user", "status"], name="membership_user_status_idx")]


class MembershipCapability(BaseModel):
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="capabilities")
    capability = models.CharField(max_length=32)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "membership_capability"
        constraints = [models.UniqueConstraint(fields=["membership", "capability"], name="membership_capability_uniq")]


class Team(BaseModel):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="teams")
    name = models.CharField(max_length=200)
    is_partner = models.BooleanField(default=False)

    class Meta:
        db_table = "team"
        constraints = [models.UniqueConstraint(fields=["organization", "name"], name="team_org_name_uniq")]


class TeamMember(BaseModel):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="members")
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="team_links")
    is_lead = models.BooleanField(default=False)
    skills = ArrayField(models.CharField(max_length=64), default=list, blank=True)

    class Meta:
        db_table = "team_member"
        constraints = [models.UniqueConstraint(fields=["team", "membership"], name="team_member_uniq")]


class Invitation(BaseModel):
    class Status(models.TextChoices):
        PENDING = "pending"
        ACCEPTED = "accepted"
        EXPIRED = "expired"
        REVOKED = "revoked"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField(max_length=254)
    role = models.CharField(max_length=16, choices=Role.choices)
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "invitation"
        indexes = [models.Index(fields=["organization", "status"], name="invitation_org_status_idx")]


class Contact(BaseModel):
    """Personne invitée à un événement sans compte."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="contacts")
    name = models.CharField(max_length=200)
    email = models.EmailField(max_length=254, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        db_table = "contact"
        indexes = [models.Index(fields=["organization", "name"], name="contact_org_name_idx")]


ACTIVE_MEMBERSHIP = Q(status=Membership.Status.ACTIVE)
