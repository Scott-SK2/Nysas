from django.conf import settings
from django.db import models

from apps.organizations.models import Organization, Tenant
from common.models import BaseModel


class Conversation(BaseModel):
    """Accès réservé à l'auteur."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    organization = models.ForeignKey(Organization, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=120, blank=True)

    class Meta:
        db_table = "conversation"
        indexes = [models.Index(fields=["user", "-updated_at"], name="conversation_user_idx")]


class Message(BaseModel):
    class Role(models.TextChoices):
        USER = "user"
        ASSISTANT = "assistant"
        TOOL = "tool"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=16, choices=Role.choices)
    # Forme neutre, indépendante du fournisseur : {"text", "tool_calls"} ou {"tool_call_id", "name", "content"}.
    content = models.JSONField(default=dict)
    linked_objects = models.JSONField(default=list)

    class Meta:
        db_table = "message"
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["conversation", "created_at"], name="message_conversation_idx")]


class AssistantProfile(BaseModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assistant_profile")
    display_name = models.CharField(max_length=60, default="Nyota")
    language = models.CharField(max_length=10, default="fr")
    autonomy_level = models.PositiveSmallIntegerField(default=1)

    class Meta:
        db_table = "assistant_profile"
        constraints = [
            models.CheckConstraint(condition=models.Q(autonomy_level__in=(1, 2)), name="assistant_profile_level_1_or_2")
        ]


class AutonomyRule(BaseModel):
    """Niveau 2 : outil que l'utilisateur a activé en exécution directe, par organisation."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="autonomy_rules")
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="+")
    tool = models.CharField(max_length=40)
    auto_execute = models.BooleanField(default=False)

    class Meta:
        db_table = "autonomy_rule"
        constraints = [models.UniqueConstraint(fields=["user", "organization", "tool"], name="autonomy_rule_uniq")]


class ActionRequest(BaseModel):
    class State(models.TextChoices):
        PROPOSED = "proposed"
        APPROVED = "approved"
        EXECUTING = "executing"
        SUCCEEDED = "succeeded"
        FAILED = "failed"
        REJECTED = "rejected"
        EXPIRED = "expired"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="action_requests")
    organization = models.ForeignKey(Organization, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="actions")
    group_id = models.UUIDField(db_index=True)
    position = models.PositiveSmallIntegerField(default=0)
    ref = models.CharField(max_length=16)  # act1, act2... : désigne l'action dans son groupe
    tool = models.CharField(max_length=40)
    arguments = models.JSONField()  # validés ; ce qui est affiché est exactement ce qui sera exécuté
    summary = models.CharField(max_length=500, blank=True)
    args_hash = models.CharField(max_length=80)  # empreinte du groupe entier
    risk = models.CharField(max_length=16)
    state = models.CharField(max_length=16, choices=State.choices, default=State.PROPOSED)
    expires_at = models.DateTimeField()
    result = models.JSONField(null=True, blank=True)
    error = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "action_request"
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["group_id", "position"], name="action_request_group_pos_uniq")]
        indexes = [models.Index(fields=["state", "expires_at"], name="action_state_expires_idx")]


class ActionApproval(BaseModel):
    action_request = models.ForeignKey(ActionRequest, on_delete=models.CASCADE, related_name="approvals")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    decision = models.CharField(max_length=8, choices=[("approve", "Approve"), ("reject", "Reject")])
    args_hash = models.CharField(max_length=80)
    decided_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "action_approval"
        constraints = [models.UniqueConstraint(fields=["action_request"], name="action_approval_single_decision")]


class AssistantUsage(BaseModel):
    """Compteurs mensuels par utilisateur et par tenant (8.8)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    month = models.DateField()
    requests = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveBigIntegerField(default=0)
    output_tokens = models.PositiveBigIntegerField(default=0)
    audio_seconds = models.PositiveIntegerField(default=0)
    estimated_cost = models.DecimalField(max_digits=12, decimal_places=6, default=0)

    class Meta:
        db_table = "assistant_usage"
        constraints = [models.UniqueConstraint(fields=["user", "tenant", "month"], name="assistant_usage_uniq")]


class AssistantQuota(BaseModel):
    """Quota mensuel propre à un tenant ; à défaut, la valeur des réglages s'applique."""

    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="assistant_quota")
    monthly_requests = models.PositiveIntegerField()

    class Meta:
        db_table = "assistant_quota"
