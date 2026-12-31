from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from common.idempotence import idempotent
from common.pagination import page_of, paginate
from common.time import validate_timezone

from . import services
from .models import Contact, Invitation, Membership, Organization, Role, Team, TeamMember, Tenant


class OrganizationSerializer(serializers.ModelSerializer):
    tenant_id = serializers.UUIDField(required=False)
    timezone = serializers.CharField(validators=[validate_timezone], required=False)
    assistant_max_autonomy_level = serializers.IntegerField(min_value=1, max_value=2, required=False)

    class Meta:
        model = Organization
        fields = [
            "id", "tenant_id", "name", "type", "timezone", "contact", "status", "assistant_max_autonomy_level",
            "created_at",
        ]  # fmt: skip
        read_only_fields = ["id", "created_at"]


class UserBriefSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    full_name = serializers.CharField(source="display_name")
    email = serializers.EmailField()


class MembershipSerializer(serializers.ModelSerializer):
    user = UserBriefSerializer(read_only=True)
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["id", "organization_id", "user", "role", "status", "expires_at", "capabilities"]

    def get_capabilities(self, obj) -> list[str]:
        return sorted(c.capability for c in obj.capabilities.all())


class TeamMemberSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="membership.user.display_name", read_only=True)

    class Meta:
        model = TeamMember
        fields = ["membership_id", "full_name", "is_lead", "skills"]


class TeamSerializer(serializers.ModelSerializer):
    members = TeamMemberSerializer(many=True, read_only=True)

    class Meta:
        model = Team
        fields = ["id", "organization_id", "name", "is_partner", "members"]
        read_only_fields = ["id", "organization_id"]


class InvitationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Invitation
        fields = ["id", "organization_id", "email", "role", "team_id", "expires_at", "status", "created_at"]


class InvitationCreate(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=Role.choices)
    team_id = serializers.UUIDField(required=False, allow_null=True)


class ContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contact
        fields = ["id", "organization_id", "name", "email", "phone"]
        read_only_fields = ["id", "organization_id"]


class OrganizationListView(APIView):
    @extend_schema(responses=page_of(OrganizationSerializer), operation_id="organizations_list")
    def get(self, request):
        return paginate(
            request, services.list_organizations(request.user), OrganizationSerializer, ordering=("name", "id")
        )

    @extend_schema(
        request=OrganizationSerializer, responses={201: OrganizationSerializer}, operation_id="organizations_create"
    )
    @idempotent
    def post(self, request):
        data = OrganizationSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data.validated_data.pop("status", None)
        organization = services.create_organization(request.user, data.validated_data)
        return Response(OrganizationSerializer(organization).data, status=201)


class OrganizationDetailView(APIView):
    @extend_schema(
        request=OrganizationSerializer, responses=OrganizationSerializer, operation_id="organizations_update"
    )
    def patch(self, request, organization_id):
        data = OrganizationSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.validated_data.pop("tenant_id", None)
        organization = services.update_organization(request.user, organization_id, data.validated_data)
        return Response(OrganizationSerializer(organization).data)


class MemberListView(APIView):
    @extend_schema(responses=page_of(MembershipSerializer), operation_id="members_list")
    def get(self, request, organization_id):
        return paginate(
            request,
            services.list_members(request.user, organization_id),
            MembershipSerializer,
            ordering=("user__full_name", "id"),
        )


class MembershipDetailView(APIView):
    @extend_schema(
        request=inline_serializer("MembershipRoleChange", {"role": serializers.ChoiceField(choices=Role.choices)}),
        responses=MembershipSerializer,
        operation_id="memberships_update",
    )
    def patch(self, request, membership_id):
        role = serializers.ChoiceField(choices=Role.choices).run_validation(request.data.get("role"))
        return Response(MembershipSerializer(services.change_role(request.user, membership_id, role)).data)

    @extend_schema(responses={204: None}, operation_id="memberships_revoke")
    def delete(self, request, membership_id):
        services.revoke_membership(request.user, membership_id)
        return Response(status=204)


class MembershipCapabilitiesView(APIView):
    @extend_schema(
        request=inline_serializer(
            "CapabilitiesUpdate", {"capabilities": serializers.ListField(child=serializers.CharField())}
        ),
        responses=MembershipSerializer,
        operation_id="memberships_capabilities",
    )
    def put(self, request, membership_id):
        capabilities = serializers.ListField(child=serializers.CharField()).run_validation(
            request.data.get("capabilities")
        )
        membership = services.set_capabilities(request.user, membership_id, capabilities)
        return Response(MembershipSerializer(membership).data)


class InvitationListView(APIView):
    @extend_schema(responses=page_of(InvitationSerializer), operation_id="invitations_list")
    def get(self, request, organization_id):
        return paginate(request, services.list_invitations(request.user, organization_id), InvitationSerializer)

    @extend_schema(request=InvitationCreate, responses={201: InvitationSerializer}, operation_id="invitations_create")
    @idempotent
    def post(self, request, organization_id):
        data = InvitationCreate(data=request.data)
        data.is_valid(raise_exception=True)
        invitation = services.invite(request.user, organization_id, **data.validated_data)
        return Response(InvitationSerializer(invitation).data, status=201)


class InvitationDetailView(APIView):
    @extend_schema(responses={204: None}, operation_id="invitations_revoke")
    def delete(self, request, invitation_id):
        services.revoke_invitation(request.user, invitation_id)
        return Response(status=204)


class InvitationAcceptView(APIView):
    authentication_classes = []
    permission_classes = []

    @extend_schema(
        request=inline_serializer(
            "InvitationAccept",
            {"full_name": serializers.CharField(required=False), "password": serializers.CharField()},
        ),
        responses={201: MembershipSerializer},
        operation_id="invitations_accept",
    )
    def post(self, request, token):
        membership = services.accept_invitation(
            token, full_name=request.data.get("full_name"), password=request.data.get("password")
        )
        return Response(MembershipSerializer(membership).data, status=201)


class TeamListView(APIView):
    @extend_schema(responses=page_of(TeamSerializer), operation_id="teams_list")
    def get(self, request, organization_id):
        return paginate(
            request, services.list_teams(request.user, organization_id), TeamSerializer, ordering=("name", "id")
        )

    @extend_schema(request=TeamSerializer, responses={201: TeamSerializer}, operation_id="teams_create")
    @idempotent
    def post(self, request, organization_id):
        data = TeamSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        team = services.create_team(request.user, organization_id, **data.validated_data)
        return Response(TeamSerializer(team).data, status=201)


class TeamDetailView(APIView):
    @extend_schema(request=TeamSerializer, responses=TeamSerializer, operation_id="teams_update")
    def patch(self, request, team_id):
        data = TeamSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        return Response(TeamSerializer(services.update_team(request.user, team_id, data.validated_data)).data)

    @extend_schema(responses={204: None}, operation_id="teams_delete")
    def delete(self, request, team_id):
        services.delete_team(request.user, team_id)
        return Response(status=204)


class TeamMemberView(APIView):
    @extend_schema(
        request=inline_serializer(
            "TeamMemberUpdate",
            {
                "is_lead": serializers.BooleanField(required=False),
                "skills": serializers.ListField(child=serializers.CharField(max_length=64), required=False),
            },
        ),
        responses=TeamMemberSerializer,
        operation_id="teams_member_set",
    )
    def put(self, request, team_id, membership_id):
        is_lead = serializers.BooleanField().run_validation(request.data.get("is_lead", False))
        skills = serializers.ListField(child=serializers.CharField(max_length=64)).run_validation(
            request.data.get("skills", [])
        )
        link = services.set_team_member(request.user, team_id, membership_id, is_lead=is_lead, skills=skills)
        return Response(TeamMemberSerializer(link).data)

    @extend_schema(responses={204: None}, operation_id="teams_member_remove")
    def delete(self, request, team_id, membership_id):
        services.remove_team_member(request.user, team_id, membership_id)
        return Response(status=204)


class ContactListView(APIView):
    @extend_schema(responses=page_of(ContactSerializer), operation_id="contacts_list")
    def get(self, request, organization_id):
        return paginate(
            request, services.list_contacts(request.user, organization_id), ContactSerializer, ordering=("name", "id")
        )

    @extend_schema(request=ContactSerializer, responses={201: ContactSerializer}, operation_id="contacts_create")
    @idempotent
    def post(self, request, organization_id):
        data = ContactSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        contact = services.create_contact(request.user, organization_id, data.validated_data)
        return Response(ContactSerializer(contact).data, status=201)


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields = ["id", "name", "status", "owner_id"]


class TenantTransferInput(serializers.Serializer):
    membership_id = serializers.UUIDField()


class TenantTransferView(APIView):
    @extend_schema(
        request=TenantTransferInput,
        responses=TenantSerializer,
        operation_id="tenants_transfer",
    )
    def post(self, request, tenant_id):
        data = TenantTransferInput(data=request.data)
        data.is_valid(raise_exception=True)
        tenant = services.transfer_tenant(request.user, tenant_id, data.validated_data["membership_id"])
        return Response(TenantSerializer(tenant).data)


class TenantCloseView(APIView):
    @extend_schema(request=None, responses=TenantSerializer, operation_id="tenants_close")
    def post(self, request, tenant_id):
        return Response(TenantSerializer(services.close_tenant(request.user, tenant_id)).data)
