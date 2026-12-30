from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from common.idempotence import idempotent
from common.pagination import page_of, paginate
from common.time import validate_timezone

from . import services
from .models import PARTICIPANT_ANSWERS, Availability, Event, EventParticipant, Reminder


class ParticipantInput(serializers.Serializer):
    membership_id = serializers.UUIDField(required=False)
    contact_id = serializers.UUIDField(required=False)

    def validate(self, attrs):
        if bool(attrs.get("membership_id")) == bool(attrs.get("contact_id")):
            raise serializers.ValidationError("Précisez membership_id ou contact_id, un seul des deux.")
        return attrs


class ParticipantSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()

    class Meta:
        model = EventParticipant
        fields = ["id", "membership_id", "contact_id", "name", "response", "responded_at"]

    def get_name(self, obj) -> str:
        return obj.membership.user.display_name if obj.membership_id else obj.contact.name


class EventSerializer(serializers.ModelSerializer):
    participants = ParticipantSerializer(many=True, read_only=True)

    class Meta:
        model = Event
        fields = [
            "id",
            "organization_id",
            "owner_id",
            "title",
            "description",
            "start_at",
            "end_at",
            "timezone",
            "location",
            "visibility",
            "status",
            "version",
            "participants",
            "created_at",
            "updated_at",
        ]


class EventWrite(serializers.Serializer):
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True)
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField()
    timezone = serializers.CharField(required=False, validators=[validate_timezone])
    location = serializers.CharField(required=False, allow_blank=True, max_length=300)
    visibility = serializers.ChoiceField(choices=Event.Visibility.choices, required=False)
    participants = ParticipantInput(many=True, required=False)


class EventUpdate(EventWrite):
    version = serializers.IntegerField()
    organization_id = None
    participants = None


class ConflictSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField()
    busy = serializers.BooleanField()
    event_id = serializers.UUIDField(required=False)
    title = serializers.CharField(required=False)


class SlotSerializer(serializers.Serializer):
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField()


class EventResult(serializers.Serializer):
    """Événement, avertissements de conflit et créneau suggéré « sans conflit dans NYSAS »."""

    event = EventSerializer()
    conflicts = ConflictSerializer(many=True)
    suggested_slot = SlotSerializer(allow_null=True)


def event_result(event, conflicts, suggestion):
    return EventResult({"event": event, "conflicts": conflicts, "suggested_slot": suggestion}).data


class EventListView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("organization", str),
            OpenApiParameter("from", OpenApiTypes.DATETIME),
            OpenApiParameter("to", OpenApiTypes.DATETIME),
        ],
        responses=page_of(EventSerializer),
        operation_id="events_list",
    )
    def get(self, request):
        params = request.query_params
        organization_id = serializers.UUIDField(allow_null=True).run_validation(params.get("organization"))
        start = serializers.DateTimeField(allow_null=True).run_validation(params.get("from"))
        end = serializers.DateTimeField(allow_null=True).run_validation(params.get("to"))
        qs = services.list_events(request.user, organization_id=organization_id, start=start, end=end)
        return paginate(request, qs, EventSerializer, ordering=("start_at", "id"))

    @extend_schema(request=EventWrite, responses={201: EventResult}, operation_id="events_create")
    @idempotent
    def post(self, request):
        data = EventWrite(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(event_result(*services.create_event(request.user, data.validated_data)), status=201)


class EventDetailView(APIView):
    @extend_schema(responses=EventSerializer, operation_id="events_retrieve")
    def get(self, request, event_id):
        return Response(EventSerializer(services.get_event(request.user, event_id)).data)

    @extend_schema(request=EventUpdate, responses=EventResult, operation_id="events_update")
    def patch(self, request, event_id):
        data = EventUpdate(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        if "version" not in fields:
            raise serializers.ValidationError({"version": ["Obligatoire."]})
        version = fields.pop("version")
        event, conflicts, suggestion, _ = services.update_event(request.user, event_id, fields, version)
        return Response(event_result(event, conflicts, suggestion))


class EventCancelView(APIView):
    @extend_schema(
        request=inline_serializer("EventCancel", {"reason": serializers.CharField(required=False)}),
        responses=EventSerializer,
        operation_id="events_cancel",
    )
    def post(self, request, event_id):
        event = services.cancel_event(request.user, event_id, reason=str(request.data.get("reason") or ""))
        return Response(EventSerializer(event).data)


class EventResponseView(APIView):
    @extend_schema(
        request=inline_serializer("EventResponse", {"response": serializers.ChoiceField(choices=PARTICIPANT_ANSWERS)}),
        responses=ParticipantSerializer,
        operation_id="events_respond",
    )
    @idempotent
    def post(self, request, event_id):
        response = serializers.ChoiceField(choices=PARTICIPANT_ANSWERS).run_validation(request.data.get("response"))
        participant = services.respond_to_event(request.user, event_id, response)
        return Response(ParticipantSerializer(participant).data)


class BusySlotSerializer(serializers.Serializer):
    membership_id = serializers.UUIDField()
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField()


class AvailabilityWrite(serializers.ModelSerializer):
    organization_id = serializers.UUIDField(write_only=True)

    class Meta:
        model = Availability
        fields = ["id", "organization_id", "membership_id", "start_at", "end_at", "kind"]
        read_only_fields = ["id", "membership_id"]


class AvailabilityView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("membership_ids", str, description="Identifiants séparés par des virgules."),
            OpenApiParameter("from", OpenApiTypes.DATETIME, required=True),
            OpenApiParameter("to", OpenApiTypes.DATETIME, required=True),
        ],
        responses=inline_serializer("BusySlots", {"busy": BusySlotSerializer(many=True)}),
        operation_id="availability_list",
    )
    def get(self, request):
        params = request.query_params
        ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=50).run_validation(
            [v for v in params.get("membership_ids", "").split(",") if v]
        )
        start = serializers.DateTimeField().run_validation(params.get("from"))
        end = serializers.DateTimeField().run_validation(params.get("to"))
        slots = services.availability(request.user, ids, start, end)
        return Response({"busy": BusySlotSerializer(slots, many=True).data})

    @extend_schema(request=AvailabilityWrite, responses={201: AvailabilityWrite}, operation_id="availability_declare")
    @idempotent
    def post(self, request):
        data = AvailabilityWrite(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        row = services.declare_availability(request.user, v["organization_id"], v["start_at"], v["end_at"], v["kind"])
        return Response(AvailabilityWrite(row).data, status=201)


class AvailabilityDetailView(APIView):
    @extend_schema(responses={204: None}, operation_id="availability_delete")
    def delete(self, request, availability_id):
        services.delete_availability(request.user, availability_id)
        return Response(status=204)


class ReminderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reminder
        fields = [
            "id",
            "event_id",
            "mission_id",
            "text",
            "remind_at",
            "offset_minutes",
            "day_before_time",
            "channels",
            "status",
        ]


class ReminderWrite(serializers.Serializer):
    event_id = serializers.UUIDField(required=False, allow_null=True)
    mission_id = serializers.UUIDField(required=False, allow_null=True)
    text = serializers.CharField(required=False, allow_blank=True, max_length=300)
    remind_at = serializers.DateTimeField(required=False, allow_null=True)
    offset_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    day_before_time = serializers.TimeField(required=False, allow_null=True)


class ReminderListView(APIView):
    @extend_schema(responses=page_of(ReminderSerializer), operation_id="reminders_list")
    def get(self, request):
        return paginate(
            request, services.list_reminders(request.user), ReminderSerializer, ordering=("remind_at", "id")
        )

    @extend_schema(request=ReminderWrite, responses={201: ReminderSerializer}, operation_id="reminders_create")
    @idempotent
    def post(self, request):
        data = ReminderWrite(data=request.data)
        data.is_valid(raise_exception=True)
        reminder = services.create_reminder(request.user, data.validated_data)
        return Response(ReminderSerializer(reminder).data, status=201)


class ReminderDetailView(APIView):
    @extend_schema(request=ReminderWrite, responses=ReminderSerializer, operation_id="reminders_update")
    def patch(self, request, reminder_id):
        data = ReminderWrite(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        reminder = services.update_reminder(request.user, reminder_id, data.validated_data)
        return Response(ReminderSerializer(reminder).data)

    @extend_schema(responses={204: None}, operation_id="reminders_cancel")
    def delete(self, request, reminder_id):
        services.cancel_reminder(request.user, reminder_id)
        return Response(status=204)
