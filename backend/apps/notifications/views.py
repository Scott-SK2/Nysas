from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from common.pagination import page_of, paginate

from . import services
from .models import DeviceToken, Notification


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


class CategoryPreference(serializers.Serializer):
    category = serializers.ChoiceField(choices=services.CATEGORIES)
    channels = serializers.ListField(child=serializers.ChoiceField(choices=services.CHANNELS), max_length=2)


class PreferencesSerializer(serializers.Serializer):
    quiet_start = serializers.TimeField(allow_null=True, required=False)
    quiet_end = serializers.TimeField(allow_null=True, required=False)
    categories = CategoryPreference(many=True, required=False)


class PreferencesView(APIView):
    @extend_schema(responses=PreferencesSerializer, operation_id="preferences_retrieve")
    def get(self, request):
        return Response(PreferencesSerializer(services.get_preferences(request.user)).data)

    @extend_schema(request=PreferencesSerializer, responses=PreferencesSerializer, operation_id="preferences_update")
    def put(self, request):
        data = PreferencesSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(PreferencesSerializer(services.update_preferences(request.user, data.validated_data)).data)


class DeviceSerializer(serializers.ModelSerializer):
    token = serializers.CharField(max_length=255, write_only=True)

    class Meta:
        model = DeviceToken
        fields = ["id", "platform", "token", "active", "last_seen_at"]
        read_only_fields = ["active", "last_seen_at"]
        extra_kwargs = {"token": {"validators": []}}


class DeviceListView(APIView):
    @extend_schema(request=DeviceSerializer, responses={201: DeviceSerializer}, operation_id="devices_register")
    def post(self, request):
        data = DeviceSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        device = services.register_device(request.user, **data.validated_data)
        return Response(DeviceSerializer(device).data, status=201)


class DeviceDetailView(APIView):
    @extend_schema(responses={204: None}, operation_id="devices_delete")
    def delete(self, request, device_id):
        services.remove_device(request.user, device_id)
        return Response(status=204)
