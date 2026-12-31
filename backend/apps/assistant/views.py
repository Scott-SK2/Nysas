from django.conf import settings
from django.core.files.uploadhandler import MemoryFileUploadHandler
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from common.errors import ValidationFailed
from common.idempotence import idempotent
from common.pagination import page_of, paginate

from . import services
from .models import AssistantProfile, AutonomyRule, Conversation, Message


class MessageInput(serializers.Serializer):
    conversation_id = serializers.UUIDField(required=False, allow_null=True)
    organization_id = serializers.UUIDField()
    text = serializers.CharField(max_length=2000)


class ActionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    ref = serializers.CharField()
    tool = serializers.CharField()
    arguments = serializers.JSONField()
    summary = serializers.CharField()
    risk = serializers.ChoiceField(choices=["lecture", "reversible", "collaboratif", "impact"])
    state = serializers.ChoiceField(
        choices=["proposed", "approved", "executing", "succeeded", "failed", "rejected", "expired"]
    )
    result = serializers.JSONField(allow_null=True)
    error = serializers.JSONField(allow_null=True)


class AssistantReply(serializers.Serializer):
    """Texte, question ou actions proposées. Une action n'est « faite » que dans l'état succeeded."""

    conversation_id = serializers.UUIDField()
    status = serializers.ChoiceField(
        choices=["answered", "needs_input", "awaiting_approval", "executing", "executed", "failed", "rejected",
                 "expired"]
    )  # fmt: skip
    text = serializers.CharField(allow_blank=True)
    missing = serializers.ListField(child=serializers.CharField())
    group = inline_serializer(
        "ActionGroup",
        {
            "id": serializers.UUIDField(),
            "args_hash": serializers.CharField(),
            "expires_at": serializers.DateTimeField(),
        },
        allow_null=True,
    )
    actions = ActionSerializer(many=True)
    warnings = serializers.ListField(child=serializers.CharField())
    conflicts = serializers.ListField(child=serializers.JSONField())
    assistant = inline_serializer(
        "AssistantIdentity", {"name": serializers.CharField(), "is_ai": serializers.BooleanField()}
    )


class DecisionInput(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["approve", "reject"])
    args_hash = serializers.CharField(max_length=80)


class RuleSerializer(serializers.ModelSerializer):
    organization_id = serializers.UUIDField()

    class Meta:
        model = AutonomyRule
        fields = ["organization_id", "tool", "auto_execute"]


class ProfileSerializer(serializers.ModelSerializer):
    autonomy_level = serializers.IntegerField(min_value=1, max_value=2, required=False)
    rules = RuleSerializer(many=True, required=False, source="user.autonomy_rules")

    class Meta:
        model = AssistantProfile
        fields = ["display_name", "language", "autonomy_level", "rules"]


class ConversationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ["id", "organization_id", "title", "created_at", "updated_at"]


class ConversationMessageSerializer(serializers.ModelSerializer):
    text = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ["id", "role", "text", "linked_objects", "created_at"]

    def get_text(self, obj) -> str:
        return obj.content.get("text") or ""


class ConversationDetailSerializer(ConversationSerializer):
    messages = serializers.SerializerMethodField()

    class Meta(ConversationSerializer.Meta):
        fields = [*ConversationSerializer.Meta.fields, "messages"]

    @extend_schema(responses=ConversationMessageSerializer(many=True))
    def get_messages(self, obj) -> list:
        # Les échanges techniques avec les outils ne sont pas restitués : seulement ce qui a été dit.
        spoken = [m for m in obj.messages.all() if m.role != Message.Role.TOOL and m.content.get("text")]
        return ConversationMessageSerializer(spoken, many=True).data


class AssistantMessageView(APIView):
    @extend_schema(request=MessageInput, responses=AssistantReply, operation_id="assistant_message")
    @idempotent(atomic=False)
    def post(self, request):
        data = MessageInput(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        reply = services.handle_message(request.user, v["organization_id"], v.get("conversation_id"), v["text"])
        return Response(AssistantReply(reply).data)


class TranscriptionInput(serializers.Serializer):
    organization_id = serializers.UUIDField()
    audio = serializers.FileField(help_text="m4a ou webm, 60 secondes au plus.")


class TranscriptionView(APIView):
    parser_classes = [MultiPartParser]

    def initialize_request(self, request, *args, **kwargs):
        # L'audio reste en mémoire : aucun fichier temporaire n'est écrit sur disque (8.7).
        request.upload_handlers = [MemoryFileUploadHandler(request)]
        return super().initialize_request(request, *args, **kwargs)

    @extend_schema(
        request={"multipart/form-data": TranscriptionInput},
        responses=inline_serializer(
            "Transcription", {"text": serializers.CharField(), "duration_seconds": serializers.FloatField()}
        ),
        operation_id="assistant_transcription",
    )
    def post(self, request):
        length = int(request.META.get("CONTENT_LENGTH") or 0)
        if length > settings.NYSAS["DICTATION_MAX_BYTES"] + 4096:
            raise ValidationFailed(fields={"audio": ["60 secondes au plus."]})
        data = TranscriptionInput(data=request.data)
        data.is_valid(raise_exception=True)
        audio = data.validated_data["audio"]
        return Response(
            services.transcribe(request.user, data.validated_data["organization_id"], audio.read(), audio.content_type)
        )


class AssistantActionView(APIView):
    @extend_schema(responses=AssistantReply, operation_id="assistant_action")
    def get(self, request, action_id):
        return Response(AssistantReply(services.get_action(request.user, action_id)).data)


class AssistantDecisionView(APIView):
    @extend_schema(request=DecisionInput, responses=AssistantReply, operation_id="assistant_decision")
    def post(self, request, action_id):
        data = DecisionInput(data=request.data)
        data.is_valid(raise_exception=True)
        reply = services.decide(request.user, action_id, **data.validated_data)
        return Response(AssistantReply(reply).data)


class AssistantProfileView(APIView):
    @extend_schema(responses=ProfileSerializer, operation_id="assistant_profile")
    def get(self, request):
        return Response(ProfileSerializer(services.get_profile(request.user)).data)

    @extend_schema(request=ProfileSerializer, responses=ProfileSerializer, operation_id="assistant_profile_update")
    def put(self, request):
        data = ProfileSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        fields["rules"] = fields.pop("user", {}).get("autonomy_rules", [])
        return Response(ProfileSerializer(services.update_profile(request.user, fields)).data)


class ConversationListView(APIView):
    @extend_schema(responses=page_of(ConversationSerializer), operation_id="conversations_list")
    def get(self, request):
        return paginate(
            request, services.list_conversations(request.user), ConversationSerializer, ordering=("-updated_at", "-id")
        )


class ConversationDetailView(APIView):
    @extend_schema(responses=ConversationDetailSerializer, operation_id="conversations_retrieve")
    def get(self, request, conversation_id):
        conversation = services.get_conversation(request.user, conversation_id)
        return Response(ConversationDetailSerializer(conversation).data)

    @extend_schema(responses={204: None}, operation_id="conversations_delete")
    def delete(self, request, conversation_id):
        services.delete_conversation(request.user, conversation_id)
        return Response(status=204)
