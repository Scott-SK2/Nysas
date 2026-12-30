"""Lot S1 : US-01 (inviter), US-11 (révoquer), capacités déléguées, équipe partenaire."""

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.missions import services as missions
from apps.missions.models import Mission
from apps.notifications import services as notifications
from apps.notifications.models import Notification
from apps.organizations.models import Invitation, Membership

from .conftest import api, idem
from .helpers import advance, lead_assignment, make_mission

pytestmark = pytest.mark.django_db
PASSWORD = "Tr3s-long-mot-de-passe!"


def invite(world, email="nouveau@example.test", role="member", actor=None, **extra):
    return api(actor or world.owner).post(
        f"/api/v1/organizations/{world.org.pk}/invitations", {"email": email, "role": role, **extra}, format="json",
        **idem(),
    )  # fmt: skip


def emailed_token():
    notifications.dispatch_outbox()
    return re.search(r"/invitations/([\w-]+)", mail.outbox[-1].body).group(1)


def test_us01_invite_accept_and_scope(world):
    assert invite(world).status_code == 201
    token = emailed_token()
    assert Invitation.objects.get(email="nouveau@example.test").token_hash != token
    accepted = api().post(f"/api/v1/invitations/{token}/accept", {"full_name": "Nouvelle Recrue", "password": PASSWORD})
    assert accepted.status_code == 201 and accepted.json()["role"] == "member"
    # Jeton déjà utilisé : refus.
    again = api().post(f"/api/v1/invitations/{token}/accept", {"full_name": "X", "password": PASSWORD})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "ALREADY_TAKEN")
    # L'invité ne voit que son périmètre.
    newcomer = Membership.objects.get(user__email="nouveau@example.test").user
    make_mission(world)
    client = api(newcomer)
    assert [o["id"] for o in client.get("/api/v1/organizations").json()["results"]] == [str(world.org.pk)]
    assert client.get("/api/v1/missions").json()["results"] == []
    assert client.get(f"/api/v1/organizations/{world.other_org.pk}/members").status_code == 404
    assert client.get(f"/api/v1/organizations/{world.org.pk}/audit").status_code == 403


def test_expired_invitation_returns_410(world):
    invite(world)
    token = emailed_token()
    Invitation.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    response = api().post(f"/api/v1/invitations/{token}/accept", {"full_name": "X", "password": PASSWORD})
    assert (response.status_code, response.json()["error"]["code"]) == (410, "INVITATION_EXPIRED")


def test_invitation_validity_is_7_days_and_revocable(world):
    created = invite(world).json()
    invitation = Invitation.objects.get(pk=created["id"])
    assert timedelta(days=6, hours=23) < invitation.expires_at - timezone.now() <= timedelta(days=7)
    token = emailed_token()
    assert api(world.owner).delete(f"/api/v1/invitations/{invitation.pk}").status_code == 204
    assert (
        api().post(f"/api/v1/invitations/{token}/accept", {"full_name": "X", "password": PASSWORD}).status_code == 410
    )
    assert api().post("/api/v1/invitations/inconnu/accept", {"full_name": "X", "password": PASSWORD}).status_code == 404


def test_existing_account_must_prove_its_password(world):
    user = world.stranger
    user.set_password(PASSWORD)
    user.save()
    invite(world, email=user.email, role="external", team_id=str(world.partner.pk))
    token = emailed_token()
    assert api().post(f"/api/v1/invitations/{token}/accept", {"password": "mauvais"}).status_code == 400
    assert api().post(f"/api/v1/invitations/{token}/accept", {"password": PASSWORD}).status_code == 201
    membership = Membership.objects.get(organization=world.org, user=user)
    # Un même utilisateur peut être external ici et owner ailleurs.
    assert membership.role == "external" and world.partner.members.filter(membership=membership).exists()
    assert Membership.objects.get(organization=world.foreign_org, user=user).role == "owner"


def test_who_can_invite_whom(world):
    assert invite(world, role="org_admin", actor=world.admin_m.user).status_code == 403  # seul le propriétaire
    assert invite(world, role="org_admin").status_code == 201
    assert invite(world, role="owner").status_code == 403
    assert invite(world, actor=world.member_m.user).status_code == 403
    assert invite(world, actor=world.lead_m.user).status_code == 403  # non délégué par défaut
    assert invite(world, email=world.member_m.user.email).status_code == 400  # déjà membre
    assert invite(world, role="member", team_id=str(world.partner.pk)).status_code == 400  # partenaire = externes
    grant = api(world.admin_m.user).put(
        f"/api/v1/memberships/{world.lead_m.pk}/capabilities", {"capabilities": ["member.invite"]}, format="json"
    )
    assert grant.status_code == 200 and grant.json()["capabilities"] == ["member.invite"]
    team = {"team_id": str(world.team.pk)}
    assert invite(world, actor=world.lead_m.user, **team).status_code == 201
    assert invite(world, email="b@example.test", role="team_lead", actor=world.lead_m.user, **team).status_code == 403


def test_delegated_capabilities_are_checked_against_the_role(world):
    client = api(world.admin_m.user)
    url = f"/api/v1/memberships/{world.member_m.pk}/capabilities"
    assert client.put(url, {"capabilities": ["audit.read"]}, format="json").status_code == 400
    assert api(world.member_m.user).post(
        "/api/v1/missions", {"organization_id": str(world.org.pk), "title": "T"}, format="json", **idem()
    ).status_code == 403  # fmt: skip
    assert client.put(url, {"capabilities": ["mission.create"]}, format="json").status_code == 200
    assert api(world.member_m.user).post(
        "/api/v1/missions", {"organization_id": str(world.org.pk), "title": "T"}, format="json", **idem()
    ).status_code == 201  # fmt: skip
    # org.create ne se délègue que par le propriétaire.
    admin_url = f"/api/v1/memberships/{world.admin_m.pk}/capabilities"
    assert client.put(admin_url, {"capabilities": ["org.create"]}, format="json").status_code == 403
    assert api(world.owner).put(admin_url, {"capabilities": ["org.create"]}, format="json").status_code == 200
    created = client.post("/api/v1/organizations", {"name": "Nouvelle ASBL", "type": "asbl"}, format="json", **idem())
    assert created.status_code == 201
    roles = dict(Membership.objects.filter(organization_id=created.json()["id"]).values_list("user_id", "role"))
    assert roles == {world.owner.pk: "owner", world.admin_m.user.pk: "org_admin"}


def test_owner_cannot_be_revoked_or_demoted(world):
    client = api(world.admin_m.user)
    assert client.delete(f"/api/v1/memberships/{world.owner_m.pk}").status_code == 403
    assert client.patch(f"/api/v1/memberships/{world.owner_m.pk}", {"role": "member"}).status_code == 403
    assert api(world.owner).patch(f"/api/v1/memberships/{world.member_m.pk}", {"role": "owner"}).status_code == 403
    world.owner_m.refresh_from_db()
    assert (world.owner_m.role, world.owner_m.status) == ("owner", "active")


def test_us11_revocation_takes_effect_on_next_request(world):
    mission = advance(world, make_mission(world), "in_progress")
    pending = make_mission(world, target="member")
    scott = api(world.scott)
    assert scott.get(f"/api/v1/missions/{mission.pk}").status_code == 200
    assert api(world.owner).delete(f"/api/v1/memberships/{world.scott_m.pk}").status_code == 204
    # Le même client, la requête suivante : refusé partout.
    assert scott.get(f"/api/v1/missions/{mission.pk}").status_code == 404
    assert scott.get("/api/v1/missions").json()["results"] == []
    assert scott.get("/api/v1/notifications").json()["results"] == []
    assert scott.get("/api/v1/assignments").json()["results"] == []
    assert scott.get(f"/api/v1/organizations/{world.org.pk}/members").status_code == 404
    assert scott.post(
        f"/api/v1/missions/{mission.pk}/transitions", {"to": "in_review", "version": mission.version + 5}
    ).status_code == 404  # fmt: skip
    # Ses missions ouvertes sont signalées : celle qu'il portait attend de nouveau un responsable.
    mission.refresh_from_db()
    assert (mission.state, mission.lead_membership_id) == ("awaiting_response", None)
    assert Notification.objects.filter(user=world.owner, kind="mission.lead_revoked", object_id=mission.pk).count() == 1
    assert AuditLog.objects.filter(action="member.revoke", object_id=world.scott_m.pk).count() == 1
    # Un collaborateur révoqué alors qu'une demande l'attendait : le demandeur est prévenu.
    api(world.owner).delete(f"/api/v1/memberships/{world.member_m.pk}")
    assert lead_assignment(pending).response == "declined"
    assert Mission.objects.get(pk=pending.pk).state == "awaiting_response"
    assert Notification.objects.filter(user=world.owner, kind="assignment.declined", object_id=pending.pk).count() == 1


def test_team_request_taken_by_a_revoked_member_reopens_for_the_team(world):
    mission = make_mission(world, target="team")
    a = lead_assignment(mission)
    missions.respond(world.member_m.user, a.pk, "accepted")
    api(world.owner).delete(f"/api/v1/memberships/{world.member_m.pk}")
    missions.respond(world.member2_m.user, a.pk, "accepted")
    assert Mission.objects.get(pk=mission.pk).lead_membership_id == world.member2_m.pk


def test_external_sees_only_teammates_and_own_teams(world):
    client = api(world.cadreur_m.user)
    members = client.get(f"/api/v1/organizations/{world.org.pk}/members").json()["results"]
    assert {m["id"] for m in members} == {str(world.scott_m.pk), str(world.cadreur_m.pk)}
    teams = client.get(f"/api/v1/organizations/{world.org.pk}/teams").json()["results"]
    assert [t["name"] for t in teams] == ["Genius Harmony"]
    assert client.get(f"/api/v1/organizations/{world.org.pk}/contacts").status_code == 403
    assert client.get(f"/api/v1/memberships/{world.member_m.pk}/capabilities").status_code == 405
    assert client.delete(f"/api/v1/memberships/{world.member_m.pk}").status_code == 404  # hors annuaire visible
    assert client.delete(f"/api/v1/memberships/{world.scott_m.pk}").status_code == 403  # visible, interdit


def test_team_management_scope(world):
    lead, admin = api(world.lead_m.user), api(world.admin_m.user)
    base = f"/api/v1/organizations/{world.org.pk}/teams"
    assert lead.post(base, {"name": "Autre"}, format="json", **idem()).status_code == 403
    created = admin.post(base, {"name": "Technique"}, format="json", **idem())
    assert created.status_code == 201
    assert admin.post(base, {"name": "Technique"}, format="json", **idem()).status_code == 400
    other = created.json()["id"]
    member = f"/members/{world.member2_m.pk}"
    assert lead.put(f"/api/v1/teams/{other}{member}", {}, format="json").status_code == 403  # pas son équipe
    assert lead.delete(f"/api/v1/teams/{world.team.pk}{member}").status_code == 204  # son équipe
    assert lead.put(f"/api/v1/teams/{world.team.pk}{member}", {"is_lead": True}, format="json").status_code == 403
    # Équipe partenaire : uniquement des prestataires externes.
    partner_member = f"/api/v1/teams/{world.partner.pk}/members/{world.member_m.pk}"
    assert admin.put(partner_member, {}, format="json").status_code == 400
    make_mission(world)
    assert admin.delete(f"/api/v1/teams/{world.partner.pk}").status_code == 400  # porte une mission ouverte
    assert admin.delete(f"/api/v1/teams/{other}").status_code == 204


def test_archived_organization_is_read_only(world):
    mission = make_mission(world)
    owner = api(world.owner)
    assert owner.patch(f"/api/v1/organizations/{world.org.pk}", {"status": "archived"}).status_code == 200
    assert owner.get(f"/api/v1/missions/{mission.pk}").status_code == 200
    refused = owner.post(
        "/api/v1/missions", {"organization_id": str(world.org.pk), "title": "T"}, format="json", **idem()
    )
    assert refused.status_code == 403
    answer = api(world.scott).post(
        f"/api/v1/assignments/{lead_assignment(mission).pk}/responses", {"response": "accepted"}, **idem()
    )
    assert answer.status_code == 403
    assert owner.patch(f"/api/v1/organizations/{world.org.pk}", {"status": "active"}).status_code == 200
