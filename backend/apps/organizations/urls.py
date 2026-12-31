from django.urls import path

from . import views

urlpatterns = [
    path("tenants/<uuid:tenant_id>/transfer", views.TenantTransferView.as_view()),
    path("tenants/<uuid:tenant_id>/close", views.TenantCloseView.as_view()),
    path("organizations", views.OrganizationListView.as_view()),
    path("organizations/<uuid:organization_id>", views.OrganizationDetailView.as_view()),
    path("organizations/<uuid:organization_id>/members", views.MemberListView.as_view()),
    path("memberships/<uuid:membership_id>", views.MembershipDetailView.as_view()),
    path("memberships/<uuid:membership_id>/capabilities", views.MembershipCapabilitiesView.as_view()),
    path("organizations/<uuid:organization_id>/invitations", views.InvitationListView.as_view()),
    path("invitations/<uuid:invitation_id>", views.InvitationDetailView.as_view()),
    path("invitations/<str:token>/accept", views.InvitationAcceptView.as_view()),
    path("organizations/<uuid:organization_id>/teams", views.TeamListView.as_view()),
    path("teams/<uuid:team_id>", views.TeamDetailView.as_view()),
    path("teams/<uuid:team_id>/members/<uuid:membership_id>", views.TeamMemberView.as_view()),
    path("organizations/<uuid:organization_id>/contacts", views.ContactListView.as_view()),
]
