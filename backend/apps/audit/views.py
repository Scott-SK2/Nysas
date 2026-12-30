from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.views import APIView

from common.pagination import page_of, paginate

from . import services
from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "created_at",
            "actor_id",
            "actor_name",
            "via",
            "action",
            "object_type",
            "object_id",
            "changes",
            "correlation_id",
        ]

    def get_actor_name(self, obj) -> str | None:
        return obj.actor.display_name if obj.actor else None


class OrganizationAuditView(APIView):
    @extend_schema(responses=page_of(AuditLogSerializer), operation_id="audit_list")
    def get(self, request, organization_id):
        return paginate(request, services.organization_log(request.user, organization_id), AuditLogSerializer)
