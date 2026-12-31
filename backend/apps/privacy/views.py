from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .models import DataRequest


class DataRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = DataRequest
        fields = ["id", "type", "status", "due_at", "created_at"]


class ExportRequestView(APIView):
    mfa_exempt = True

    @extend_schema(request=None, responses={202: DataRequestSerializer}, operation_id="me_export")
    def post(self, request):
        return Response(DataRequestSerializer(services.request_export(request.user)).data, status=202)


class ExportDownloadView(APIView):
    """Accès par le jeton reçu par e-mail, sans session : un compte clôturé doit pouvoir retirer son export."""

    authentication_classes: list = []
    permission_classes: list = []

    @extend_schema(
        request=None,
        responses=inline_serializer(
            "ExportDownload", {"url": serializers.CharField(), "expires_at": serializers.DateTimeField()}
        ),
        operation_id="me_export_download",
        auth=[],
    )
    def post(self, request, token):
        return Response(services.export_download(token))
