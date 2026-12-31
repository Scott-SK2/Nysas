from drf_spectacular.utils import extend_schema, extend_schema_field, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from common.authentication import REFRESH_COOKIE, check_csrf, clear_session_cookies, set_session_cookies
from common.errors import NotAuthenticated, ValidationFailed, error_body
from common.time import validate_timezone

from . import services
from .models import User


class TokenRequest(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField()
    otp = serializers.CharField(required=False, allow_blank=True)
    use_cookies = serializers.BooleanField(
        required=False, default=False, help_text="Web : les jetons sont posés en cookies httpOnly, réponse 204."
    )


class TokenPair(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()


class RefreshRequest(serializers.Serializer):
    refresh = serializers.CharField(required=False, help_text="Absent : le cookie de session est utilisé.")


class MembershipBrief(serializers.Serializer):
    membership_id = serializers.UUIDField(source="id")
    organization_id = serializers.UUIDField()
    organization_name = serializers.CharField(source="organization.name")
    role = serializers.CharField()
    capabilities = serializers.SerializerMethodField()
    can_use_assistant = serializers.SerializerMethodField()

    def get_capabilities(self, obj) -> list[str]:
        from apps.organizations.access import DELEGABLE, ROLE_CAPABILITIES

        granted = {c.capability for c in obj.capabilities.all()} & DELEGABLE[obj.role]
        return sorted(ROLE_CAPABILITIES[obj.role] | granted)

    def get_can_use_assistant(self, obj) -> bool:
        from django.conf import settings

        return obj.role in settings.NYSAS["ASSISTANT_ROLES"]


class MeSerializer(serializers.ModelSerializer):
    timezone = serializers.CharField(validators=[validate_timezone])
    mfa_required = serializers.SerializerMethodField()
    memberships = serializers.SerializerMethodField()
    owned_tenants = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id", "email", "full_name", "locale", "timezone", "mfa_enabled", "mfa_required", "memberships",
            "owned_tenants",
        ]  # fmt: skip
        read_only_fields = ["id", "email", "mfa_enabled"]

    def get_mfa_required(self, obj) -> bool:
        """Vrai si l'enrôlement MFA conditionne l'accès : rôle concerné, et règle appliquée dans cet environnement."""
        from django.conf import settings

        return settings.NYSAS["MFA_ENFORCED"] and obj.mfa_required

    @extend_schema_field(
        inline_serializer("OwnedTenant", {"id": serializers.UUIDField(), "name": serializers.CharField()}, many=True)
    )
    def get_owned_tenants(self, obj) -> list:
        """Espaces clients actifs dont la personne est propriétaire : à transférer ou fermer avant de partir."""
        return [{"id": str(t.pk), "name": t.name} for t in obj.owned_tenants.filter(status="active")]

    @extend_schema_field(MembershipBrief(many=True))
    def get_memberships(self, obj) -> list:
        from apps.organizations.access import active_memberships

        rows = active_memberships(obj).select_related("organization").prefetch_related("capabilities")
        return MembershipBrief(rows.order_by("organization__name"), many=True).data


class PublicView(APIView):
    authentication_classes = []
    permission_classes = []


class TokenView(PublicView):
    @extend_schema(request=TokenRequest, responses={200: TokenPair, 204: None}, operation_id="auth_token")
    def post(self, request):
        data = TokenRequest(data=request.data)
        data.is_valid(raise_exception=True)
        use_cookies = data.validated_data.pop("use_cookies")
        tokens = services.login(**data.validated_data)
        if not use_cookies:
            return Response(TokenPair(tokens).data)
        response = Response(status=204)
        set_session_cookies(response, tokens)
        return response


class RefreshView(PublicView):
    @extend_schema(request=RefreshRequest, responses={200: TokenPair, 204: None}, operation_id="auth_refresh")
    def post(self, request):
        data = RefreshRequest(data=request.data)
        data.is_valid(raise_exception=True)
        if data.validated_data.get("refresh"):
            return Response(TokenPair(services.refresh(data.validated_data["refresh"])).data)
        cookie = request.COOKIES.get(REFRESH_COOKIE)
        if not cookie:
            raise NotAuthenticated()
        try:
            tokens = services.refresh(cookie, csrf_check=lambda token: check_csrf(request, token))
        except NotAuthenticated:
            response = Response(error_body(NotAuthenticated.code, "Session expirée."), status=401)
            clear_session_cookies(response)
            return response
        response = Response(status=204)
        set_session_cookies(response, tokens)
        return response


class LogoutView(PublicView):
    @extend_schema(request=RefreshRequest, responses={204: None}, operation_id="auth_logout")
    def post(self, request):
        data = RefreshRequest(data=request.data)
        data.is_valid(raise_exception=True)
        token = data.validated_data.get("refresh") or request.COOKIES.get(REFRESH_COOKIE)
        if token:
            services.logout(token)
        response = Response(status=204)
        clear_session_cookies(response)
        return response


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

    @extend_schema(
        request=inline_serializer("AccountDeletion", {"password": serializers.CharField()}),
        responses={204: None},
        operation_id="me_delete",
    )
    def delete(self, request):
        """Clôt le compte tout de suite ; les données personnelles sont effacées 30 jours plus tard."""
        from apps.privacy import services as privacy

        password = request.data.get("password") if isinstance(request.data, dict) else None
        if not isinstance(password, str) or not password:
            raise ValidationFailed(fields={"password": ["Confirmez avec votre mot de passe."]})
        privacy.close_account(request.user, password)
        response = Response(status=204)
        clear_session_cookies(response)
        return response
