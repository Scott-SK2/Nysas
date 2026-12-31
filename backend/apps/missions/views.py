from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.agenda.views import EventSerializer
from apps.audit.views import AuditLogSerializer
from common.idempotence import idempotent
from common.pagination import page_of, paginate

from . import services
from .models import (
    ASSIGNMENT_ANSWERS,
    COMMENT_KINDS_WRITABLE,
    Comment,
    Mission,
    MissionAssignment,
    Project,
    State,
    TaskItem,
)


class PersonSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    full_name = serializers.CharField(source="display_name")


class EventBriefSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField()
    timezone = serializers.CharField()
    location = serializers.CharField()
    status = serializers.CharField()


class AssignmentSerializer(serializers.ModelSerializer):
    target_name = serializers.SerializerMethodField()
    responded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = MissionAssignment
        fields = [
            "id",
            "mission_id",
            "membership_id",
            "team_id",
            "target_name",
            "is_lead_target",
            "response",
            "response_reason",
            "responded_by_id",
            "responded_by_name",
            "responded_at",
            "sent_at",
            "due_at",
        ]

    def get_target_name(self, obj) -> str:
        return obj.membership.user.display_name if obj.membership_id else obj.team.name

    def get_responded_by_name(self, obj) -> str | None:
        return obj.responded_by.user.display_name if obj.responded_by_id else None


class MissionSerializer(serializers.ModelSerializer):
    event = EventBriefSerializer(read_only=True)
    requester = PersonSerializer(read_only=True)
    validator = PersonSerializer(read_only=True)
    lead = serializers.SerializerMethodField()
    lead_response = serializers.SerializerMethodField()
    overdue = serializers.SerializerMethodField()

    class Meta:
        model = Mission
        fields = [
            "id",
            "organization_id",
            "project_id",
            "event",
            "title",
            "brief",
            "location",
            "requester",
            "validator",
            "lead",
            "lead_response",
            "due_at",
            "response_due_at",
            "priority",
            "deliverables",
            "state",
            "overdue",
            "version",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(
        inline_serializer(
            "MissionLead",
            {"membership_id": serializers.UUIDField(), "full_name": serializers.CharField()},
            allow_null=True,
        )
    )
    def get_lead(self, obj) -> dict | None:
        if not obj.lead_membership_id:
            return None
        return {"membership_id": str(obj.lead_membership_id), "full_name": obj.lead_membership.user.display_name}

    @extend_schema_field(serializers.ChoiceField(choices=MissionAssignment.Response.choices, allow_null=True))
    def get_lead_response(self, obj) -> str | None:
        """Réponse à la demande principale : sans réponse, refus et délai dépassé restent distincts (US-08)."""
        for assignment in obj.assignments.all():
            if assignment.is_lead_target and assignment.removed_at is None:
                return assignment.response
        return None

    def get_overdue(self, obj) -> bool:
        return services.is_overdue(obj)


class MissionDetailSerializer(MissionSerializer):
    assignments = serializers.SerializerMethodField()

    class Meta(MissionSerializer.Meta):
        fields = [*MissionSerializer.Meta.fields, "assignments"]

    @extend_schema(responses=page_of(AssignmentSerializer))
    def get_assignments(self, obj) -> list:
        actor = self.context["request"].user
        return AssignmentSerializer(services.visible_assignments(actor, obj), many=True).data


class TargetInput(serializers.Serializer):
    membership_id = serializers.UUIDField(required=False)
    team_id = serializers.UUIDField(required=False)

    def validate(self, attrs):
        if bool(attrs.get("membership_id")) == bool(attrs.get("team_id")):
            raise serializers.ValidationError("Précisez membership_id ou team_id, un seul des deux.")
        return attrs


class MissionWrite(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    brief = serializers.CharField(required=False, allow_blank=True)
    location = serializers.CharField(required=False, allow_blank=True, max_length=300)
    deliverables = serializers.CharField(required=False, allow_blank=True)
    priority = serializers.ChoiceField(choices=Mission.Priority.choices, required=False)
    due_at = serializers.DateTimeField(required=False, allow_null=True)
    response_due_at = serializers.DateTimeField(required=False, allow_null=True)
    validator_id = serializers.UUIDField(required=False, allow_null=True)
    project_id = serializers.UUIDField(required=False, allow_null=True)
    event_id = serializers.UUIDField(required=False, allow_null=True)


class MissionCreate(MissionWrite):
    organization_id = serializers.UUIDField()
    target = TargetInput(required=False)
    send = serializers.BooleanField(required=False, default=False)


class MissionUpdate(MissionWrite):
    version = serializers.IntegerField()


class TransitionInput(serializers.Serializer):
    to = serializers.ChoiceField(choices=State.choices)
    reason = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=500)
    version = serializers.IntegerField()


class AssignmentCreate(TargetInput):
    is_lead_target = serializers.BooleanField(required=False, default=False)


class ResponseInput(serializers.Serializer):
    response = serializers.ChoiceField(choices=ASSIGNMENT_ANSWERS)
    message = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=2000)


class PendingAssignmentSerializer(AssignmentSerializer):
    mission = MissionSerializer(read_only=True)

    class Meta(AssignmentSerializer.Meta):
        fields = [*AssignmentSerializer.Meta.fields, "mission"]


class CommentSerializer(serializers.ModelSerializer):
    author = PersonSerializer(read_only=True)
    kind = serializers.ChoiceField(choices=COMMENT_KINDS_WRITABLE, required=False)

    class Meta:
        model = Comment
        fields = ["id", "mission_id", "author", "body", "kind", "created_at"]
        read_only_fields = ["id", "mission_id", "created_at"]


class TaskSerializer(serializers.ModelSerializer):
    assignee_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = TaskItem
        fields = ["id", "mission_id", "title", "assignee_id", "done", "position"]
        read_only_fields = ["id", "mission_id"]


class ProjectSerializer(serializers.ModelSerializer):
    lead_membership_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = Project
        fields = ["id", "organization_id", "name", "lead_membership_id", "status", "start_date", "end_date"]
        read_only_fields = ["id", "organization_id"]


class TodaySerializer(serializers.Serializer):
    date = serializers.DateField()
    events = EventSerializer(many=True)
    missions_at_risk = MissionSerializer(many=True)
    pending_responses = PendingAssignmentSerializer(many=True)
    decisions = MissionSerializer(many=True)


def _detail(request, mission, status=200):
    mission = services.get_mission(request.user, mission.pk)
    return Response(MissionDetailSerializer(mission, context={"request": request}).data, status=status)


class MissionListView(APIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("organization", str),
            OpenApiParameter("state", str),
            OpenApiParameter("assignee", str),
            OpenApiParameter("priority", str),
            OpenApiParameter("project", str),
            OpenApiParameter("overdue", bool),
            OpenApiParameter("from", OpenApiTypes.DATETIME),
            OpenApiParameter("to", OpenApiTypes.DATETIME),
        ],
        responses=page_of(MissionSerializer),
        operation_id="missions_list",
    )
    def get(self, request):
        p = request.query_params
        uuid, when = serializers.UUIDField(allow_null=True), serializers.DateTimeField(allow_null=True)
        filters = {
            "organization": uuid.run_validation(p.get("organization")),
            "assignee": uuid.run_validation(p.get("assignee")),
            "project": uuid.run_validation(p.get("project")),
            "state": serializers.ChoiceField(choices=State.choices, allow_null=True).run_validation(p.get("state")),
            "priority": serializers.ChoiceField(choices=Mission.Priority.choices, allow_null=True).run_validation(
                p.get("priority")
            ),
            "overdue": p.get("overdue") in ("1", "true"),
            "from": when.run_validation(p.get("from")),
            "to": when.run_validation(p.get("to")),
        }
        return paginate(request, services.list_missions(request.user, filters), MissionSerializer)

    @extend_schema(request=MissionCreate, responses={201: MissionDetailSerializer}, operation_id="missions_create")
    @idempotent
    def post(self, request):
        data = MissionCreate(data=request.data)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        mission = services.create_mission(request.user, fields.pop("organization_id"), fields)
        return _detail(request, mission, status=201)


class MissionDetailView(APIView):
    @extend_schema(responses=MissionDetailSerializer, operation_id="missions_retrieve")
    def get(self, request, mission_id):
        return _detail(request, services.get_mission(request.user, mission_id))

    @extend_schema(request=MissionUpdate, responses=MissionDetailSerializer, operation_id="missions_update")
    def patch(self, request, mission_id):
        if "state" in request.data:
            raise serializers.ValidationError({"state": ["L'état change par la route /transitions."]})
        data = MissionUpdate(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        if "version" not in fields:
            raise serializers.ValidationError({"version": ["Obligatoire."]})
        mission = services.update_mission(request.user, mission_id, fields, fields.pop("version"))
        return _detail(request, mission)


class MissionTransitionView(APIView):
    @extend_schema(request=TransitionInput, responses=MissionDetailSerializer, operation_id="missions_transition")
    def post(self, request, mission_id):
        data = TransitionInput(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        mission = services.transition(
            request.user, mission_id, v["to"], reason=v.get("reason") or "", version=v["version"]
        )
        return _detail(request, mission)


class MissionAssignmentListView(APIView):
    @extend_schema(request=AssignmentCreate, responses={201: AssignmentSerializer}, operation_id="assignments_create")
    @idempotent
    def post(self, request, mission_id):
        data = AssignmentCreate(data=request.data)
        data.is_valid(raise_exception=True)
        assignment = services.add_assignment(request.user, mission_id, **data.validated_data)
        return Response(AssignmentSerializer(assignment).data, status=201)


class AssignmentListView(APIView):
    @extend_schema(responses=page_of(PendingAssignmentSerializer), operation_id="assignments_pending")
    def get(self, request):
        """Demandes en attente d'une réponse de l'utilisateur connecté."""
        return paginate(request, services.pending_assignments(request.user), PendingAssignmentSerializer)


class AssignmentDetailView(APIView):
    @extend_schema(responses={204: None}, operation_id="assignments_remove")
    def delete(self, request, assignment_id):
        services.remove_assignment(request.user, assignment_id)
        return Response(status=204)


class AssignmentResponseView(APIView):
    @extend_schema(request=ResponseInput, responses=AssignmentSerializer, operation_id="assignments_respond")
    @idempotent
    def post(self, request, assignment_id):
        data = ResponseInput(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        assignment = services.respond(request.user, assignment_id, v["response"], v.get("message") or "")
        return Response(AssignmentSerializer(assignment).data)


class CommentListView(APIView):
    @extend_schema(responses=page_of(CommentSerializer), operation_id="comments_list")
    def get(self, request, mission_id):
        return paginate(
            request, services.list_comments(request.user, mission_id), CommentSerializer, ordering=("created_at", "id")
        )

    @extend_schema(request=CommentSerializer, responses={201: CommentSerializer}, operation_id="comments_create")
    @idempotent
    def post(self, request, mission_id):
        data = CommentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        comment = services.add_comment(request.user, mission_id, v["body"], v.get("kind", "comment"))
        return Response(CommentSerializer(comment).data, status=201)


class TaskListView(APIView):
    @extend_schema(
        responses=inline_serializer("TaskList", {"results": TaskSerializer(many=True)}), operation_id="tasks_list"
    )
    def get(self, request, mission_id):
        return Response({"results": TaskSerializer(services.list_tasks(request.user, mission_id), many=True).data})

    @extend_schema(request=TaskSerializer, responses={201: TaskSerializer}, operation_id="tasks_create")
    @idempotent
    def post(self, request, mission_id):
        data = TaskSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(
            TaskSerializer(services.add_task(request.user, mission_id, data.validated_data)).data, status=201
        )


class TaskDetailView(APIView):
    @extend_schema(request=TaskSerializer, responses=TaskSerializer, operation_id="tasks_update")
    def patch(self, request, task_id):
        data = TaskSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        return Response(TaskSerializer(services.update_task(request.user, task_id, data.validated_data)).data)


class MissionHistoryView(APIView):
    @extend_schema(responses=page_of(AuditLogSerializer), operation_id="missions_history")
    def get(self, request, mission_id):
        return paginate(
            request, services.history(request.user, mission_id), AuditLogSerializer, ordering=("created_at", "id")
        )


class TodayView(APIView):
    @extend_schema(responses=TodaySerializer, operation_id="today")
    def get(self, request):
        return Response(TodaySerializer(services.today(request.user), context={"request": request}).data)


class ProjectListView(APIView):
    @extend_schema(responses=page_of(ProjectSerializer), operation_id="projects_list")
    def get(self, request, organization_id):
        return paginate(request, services.list_projects(request.user, organization_id), ProjectSerializer)

    @extend_schema(request=ProjectSerializer, responses={201: ProjectSerializer}, operation_id="projects_create")
    @idempotent
    def post(self, request, organization_id):
        data = ProjectSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        project = services.create_project(request.user, organization_id, data.validated_data)
        return Response(ProjectSerializer(project).data, status=201)


class ProjectDetailView(APIView):
    @extend_schema(request=ProjectSerializer, responses=ProjectSerializer, operation_id="projects_update")
    def patch(self, request, project_id):
        data = ProjectSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        return Response(ProjectSerializer(services.update_project(request.user, project_id, data.validated_data)).data)
