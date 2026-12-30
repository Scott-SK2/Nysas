from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from common.time import validate_timezone

from . import services
from .models import User


class TokenRequest(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField()
    otp = serializers.CharField(required=False, allow_blank=True)


class TokenPair(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()


class RefreshRequest(serializers.Serializer):
    refresh = serializers.CharField()


class MeSerializer(serializers.ModelSerializer):
    timezone = serializers.CharField(validators=[validate_timezone])
    mfa_required = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = ["id", "email", "full_name", "locale", "timezone", "mfa_enabled", "mfa_required"]
        read_only_fields = ["id", "email", "mfa_enabled"]


class PublicView(APIView):
    authentication_classes = []
    permission_classes = []


class TokenView(PublicView):
    @extend_schema(request=TokenRequest, responses=TokenPair, operation_id="auth_token")
    def post(self, request):
        data = TokenRequest(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(services.login(**data.validated_data))


class RefreshView(PublicView):
    @extend_schema(request=RefreshRequest, responses=TokenPair, operation_id="auth_refresh")
    def post(self, request):
        data = RefreshRequest(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(services.refresh(data.validated_data["refresh"]))


class LogoutView(PublicView):
    @extend_schema(request=RefreshRequest, responses={204: None}, operation_id="auth_logout")
    def post(self, request):
        data = RefreshRequest(data=request.data)
        data.is_valid(raise_exception=True)
        services.logout(data.validated_data["refresh"])
        return Response(status=204)


class MfaEnrollView(APIView):
    mfa_exempt = True

    @extend_schema(
        request=None,
        responses=inline_serializer("MfaEnrollment", {"otpauth_url": serializers.CharField()}),
        operation_id="auth_mfa_enroll",
    )
    def post(self, request):
        return Response(services.mfa_enroll(request.user))


class MfaVerifyView(APIView):
    mfa_exempt = True

    @extend_schema(
        request=inline_serializer("MfaVerifyRequest", {"code": serializers.CharField()}),
        responses=inline_serializer(
            "MfaBackupCodes", {"backup_codes": serializers.ListField(child=serializers.CharField())}
        ),
        operation_id="auth_mfa_verify",
    )
    def post(self, request):
        code = serializers.CharField().run_validation(request.data.get("code"))
        return Response(services.mfa_verify(request.user, code))


class PasswordResetView(PublicView):
    @extend_schema(
        request=inline_serializer("PasswordResetRequest", {"email": serializers.EmailField()}),
        responses={202: None},
        operation_id="auth_password_reset",
    )
    def post(self, request):
        email = serializers.EmailField().run_validation(request.data.get("email"))
        services.request_password_reset(email)
        return Response(status=202)


class PasswordConfirmView(PublicView):
    @extend_schema(
        request=inline_serializer(
            "PasswordConfirmRequest", {"token": serializers.CharField(), "password": serializers.CharField()}
        ),
        responses={204: None},
        operation_id="auth_password_confirm",
    )
    def post(self, request):
        token = serializers.CharField().run_validation(request.data.get("token"))
        password = serializers.CharField().run_validation(request.data.get("password"))
        services.confirm_password_reset(token, password)
        return Response(status=204)


class MeView(APIView):
    mfa_exempt = True

    @extend_schema(responses=MeSerializer, operation_id="me_retrieve")
    def get(self, request):
        return Response(MeSerializer(request.user).data)

    @extend_schema(request=MeSerializer, responses=MeSerializer, operation_id="me_update")
    def patch(self, request):
        data = MeSerializer(request.user, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        user = services.update_profile(request.user, data.validated_data)
        return Response(MeSerializer(user).data)
