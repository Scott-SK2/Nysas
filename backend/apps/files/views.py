from django.conf import settings
from django.core import signing
from django.http import FileResponse, HttpResponse
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.parsers import BaseParser
from rest_framework.response import Response
from rest_framework.views import APIView

from common.errors import NotFound, ValidationFailed
from common.idempotence import idempotent
from common.pagination import page_of, paginate

from . import services
from .models import File
from .storage import SIGN_SALT, LocalStorage, get_storage


class FileSerializer(serializers.ModelSerializer):
    uploader_name = serializers.CharField(source="uploader.display_name", read_only=True)
    mission_id = serializers.UUIDField(source="attachment.mission_id", read_only=True, allow_null=True)
    event_id = serializers.UUIDField(source="attachment.event_id", read_only=True, allow_null=True)
    comment_id = serializers.UUIDField(source="attachment.comment_id", read_only=True, allow_null=True)
    uploaded = serializers.SerializerMethodField()

    class Meta:
        model = File
        fields = [
            "id", "name", "mime", "size", "scan_status", "uploaded", "uploader_id", "uploader_name", "mission_id",
            "event_id", "comment_id", "created_at",
        ]  # fmt: skip

    def get_uploaded(self, obj) -> bool:
        return obj.uploaded_at is not None


class FileReserveInput(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    mime = serializers.CharField(max_length=120)
    size = serializers.IntegerField(min_value=1)
    mission_id = serializers.UUIDField(required=False)
    event_id = serializers.UUIDField(required=False)
    comment_id = serializers.UUIDField(required=False)


class UploadSerializer(serializers.Serializer):
    url = serializers.CharField()
    method = serializers.CharField()
    headers = serializers.DictField(child=serializers.CharField())


class FileReservation(serializers.Serializer):
    file = FileSerializer()
    upload = UploadSerializer()


class FileListCreateView(APIView):
    @extend_schema(request=FileReserveInput, responses={201: FileReservation}, operation_id="files_reserve")
    @idempotent
    def post(self, request):
        data = FileReserveInput(data=request.data)
        data.is_valid(raise_exception=True)
        file, upload = services.reserve(request.user, data.validated_data)
        return Response(FileReservation({"file": file, "upload": upload}).data, status=201)


class FileCompleteView(APIView):
    @extend_schema(request=None, responses=FileSerializer, operation_id="files_complete")
    def post(self, request, file_id):
        return Response(FileSerializer(services.complete(request.user, file_id)).data)


class FileDownloadView(APIView):
    @extend_schema(
        responses=inline_serializer(
            "FileDownload", {"url": serializers.CharField(), "expires_at": serializers.DateTimeField()}
        ),
        operation_id="files_download",
    )
    def get(self, request, file_id):
        return Response(services.download_url(request.user, file_id))


class FileDetailView(APIView):
    @extend_schema(responses={204: None}, operation_id="files_delete")
    def delete(self, request, file_id):
        services.delete(request.user, file_id)
        return Response(status=204)


class MissionFilesView(APIView):
    @extend_schema(responses=page_of(FileSerializer), operation_id="missions_files")
    def get(self, request, mission_id):
        return paginate(request, services.list_files(request.user, mission_id=mission_id), FileSerializer)


class EventFilesView(APIView):
    @extend_schema(responses=page_of(FileSerializer), operation_id="events_files")
    def get(self, request, event_id):
        return paginate(request, services.list_files(request.user, event_id=event_id), FileSerializer)


class RawParser(BaseParser):
    media_type = "*/*"

    def parse(self, stream, media_type=None, parser_context=None):
        return stream


class LocalContentView(APIView):
    """Stockage local uniquement (développement, tests) : tient le rôle des URL signées de R2.

    L'URL signée est le seul droit d'accès, comme chez R2 : elle n'est délivrée qu'après contrôle des droits.
    """

    authentication_classes: list = []
    permission_classes: list = []
    parser_classes = [RawParser]

    def _open(self, token, op, max_age):
        storage = get_storage() if settings.FILE_STORAGE == "local" else None
        if not isinstance(storage, LocalStorage):
            raise NotFound()
        try:
            payload = signing.loads(token, salt=SIGN_SALT, max_age=max_age)
        except signing.BadSignature:
            raise NotFound()
        if payload.get("op") != op:
            raise NotFound()
        return storage, payload

    @extend_schema(exclude=True)
    def put(self, request, token):
        storage, payload = self._open(token, "put", settings.NYSAS["FILE_UPLOAD_URL_SECONDS"])
        data = request.data.read(payload["s"] + 1)
        if len(data) != payload["s"]:
            raise ValidationFailed("La taille envoyée ne correspond pas à la taille annoncée.")
        storage.put(payload["k"], data, request.content_type)
        return HttpResponse(status=200)

    @extend_schema(exclude=True)
    def get(self, request, token):
        storage, payload = self._open(token, "get", settings.NYSAS["FILE_DOWNLOAD_URL_SECONDS"])
        path = storage.path(payload["k"])
        if not path.is_file():
            raise NotFound()
        response = FileResponse(path.open("rb"), as_attachment=True, filename=payload["n"])
        response["Content-Type"] = "application/octet-stream"
        response["X-Content-Type-Options"] = "nosniff"
        return response
