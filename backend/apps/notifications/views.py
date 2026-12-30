from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from common.pagination import page_of, paginate

from . import services
from .models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ["id", "kind", "organization_id", "object_type", "object_id", "payload", "read_at", "created_at"]


class NotificationListView(APIView):
    @extend_schema(
        parameters=[OpenApiParameter("unread", bool)],
        responses=page_of(NotificationSerializer),
        operation_id="notifications_list",
    )
    def get(self, request):
        unread = request.query_params.get("unread") in ("1", "true")
        return paginate(request, services.list_notifications(request.user, unread), NotificationSerializer)


class NotificationReadView(APIView):
    @extend_schema(request=None, responses=NotificationSerializer, operation_id="notifications_read")
    def post(self, request, notification_id):
        return Response(NotificationSerializer(services.mark_read(request.user, notification_id)).data)
