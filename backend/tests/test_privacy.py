"""Lot S5 (US-17, 11.3) : export, clôture puis effacement du compte, transfert d'espace client, conservation."""

import json
import re
from datetime import timedelta

import pytest
from django.core import mail, serializers
from django.utils import timezone

from apps.accounts.models import User
from apps.agenda.models import Reminder
from apps.assistant.models import Conversation, Message
from apps.audit.models import AuditLog
from apps.files.models import Attachment, File
from apps.files.storage import get_storage
from apps.missions.models import Comment, Mission
from apps.notifications import services as notifications
from apps.notifications.models import DeviceToken, Notification
from apps.organizations import services as orgs
from apps.organizations.models import Invitation, Membership
from apps.privacy import services
from apps.privacy.models import DataRequest

from .conftest import api, future, idem
from .helpers import make_mission

pytestmark = pytest.mark.django_db
PASSWORD = "Essai-Nysas-2027-prive!"


@pytest.fixture(autouse=True)
def passwords(world):
    for user in (world.owner, world.scott):
        user.set_password(PASSWORD)
        user.save()
    User.objects.filter(pk=world.scott.pk).update(mfa_enabled=False)
    world.scott.mfa_enabled = False


@pytest.fixture(autouse=True)
def storage_dir(settings, tmp_path):
    settings.FILES_LOCAL_DIR = str(tmp_path)


def link_from_mail(message):
    return re.search(r"/export/(\S+)", message.body).group(1)


def run(commit):
    """Exécute les tâches planifiées à la validation, puis l'outbox."""
    return commit(execute=True)


def test_export_is_built_offline_and_fetched_by_emailed_link(world, django_capture_on_commit_callbacks):
    mission = make_mission(world, title="Captation de la conférence")
    Comment.objects.create(mission=mission, author=world.scott, body="Je viens avec deux caméras.")
    Comment.objects.create(mission=mission, author=world.owner, body="Mot du dirigeant, pas de Scott.")
    conversation = Conversation.objects.create(user=world.scott, organization=world.org, title="Essai")
    Message.objects.create(conversation=conversation, role="user", content={"text": "Quelles sont mes missions ?"})
    with run(django_capture_on_commit_callbacks):
        reply = api(world.scott).post("/api/v1/me/export")
    assert reply.status_code == 202 and reply.json()["status"] == "pending"
    notifications.dispatch_outbox()
    message = next(m for m in mail.outbox if m.to == [world.scott.email])
    token = link_from_mail(message)
    link = api().post(f"/api/v1/me/export/{token}").json()
    archive = json.loads(b"".join(api().get(link["url"]).streaming_content))
    assert archive["profil"]["email"] == world.scott.email
    assert [m["titre"] for m in archive["missions"]] == ["Captation de la conférence"]
    assert [c["texte"] for c in archive["commentaires"]] == ["Je viens avec deux caméras."]  # pas ceux d'autrui
    assert archive["assistant"]["conversations"][0]["messages"][0]["texte"] == "Quelles sont mes missions ?"
    assert world.owner.email not in json.dumps(archive)  # aucune donnée d'une autre personne
    # Traçabilité (11.1), jeton haché, lien inutilisable une fois expiré.
    assert (
        AuditLog.objects.filter(actor=world.scott, action__in=["user.export_request", "user.export_download"]).count()
        == 2
    )
    request = DataRequest.objects.get(user=world.scott)
    assert request.status == "done" and token not in (request.token_hash or "") and len(request.token_hash) == 64
    DataRequest.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    assert api().post(f"/api/v1/me/export/{token}").status_code == 404
    assert services.apply_retention()["exports"] == 1 and get_storage().size(request.storage_key) is None
    assert api().post("/api/v1/me/export/jeton-invente").status_code == 404
    assert api().post("/api/v1/me/export").status_code == 401


def test_export_requests_are_replayable_and_limited(world, django_capture_on_commit_callbacks):
    client = api(world.scott)
    first = client.post("/api/v1/me/export").json()
    assert client.post("/api/v1/me/export").json()["id"] == first["id"]  # demande en cours : la même
    assert services.build_export(first["id"]) == "done" and services.build_export(first["id"]) == "skipped"
    for _ in range(2):
        request_id = client.post("/api/v1/me/export").json()["id"]
        services.build_export(request_id)
    assert client.post("/api/v1/me/export").status_code == 429


def test_owner_must_transfer_or_close_the_tenant_before_leaving(world):
    client = api(world.owner)
    refused = client.delete("/api/v1/me", {"password": PASSWORD})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "TENANT_OWNER")
    assert client.get("/api/v1/me").json()["owned_tenants"] == [{"id": str(world.tenant.pk), "name": "Client SA"}]
    url = f"/api/v1/tenants/{world.tenant.pk}/transfer"
    # Seul un administrateur actif de l'espace client peut le recevoir ; seul le propriétaire le transfère.
    assert client.post(url, {"membership_id": str(world.member_m.pk)}).status_code == 400
    assert api(world.admin_m.user).post(url, {"membership_id": str(world.admin_m.pk)}).status_code == 404
    assert api(world.stranger).post(url, {"membership_id": str(world.admin_m.pk)}).status_code == 404
    assert client.post(url, {"membership_id": str(world.admin_m.pk)}).status_code == 200
    world.tenant.refresh_from_db()
    admin = world.admin_m.user
    assert world.tenant.owner_id == admin.pk
    roles = dict(Membership.objects.filter(user=admin).values_list("organization__name", "role"))
    assert roles == {"Client SA": "owner", "Filiale": "owner"}  # propriétaire de toutes les organisations
    assert set(Membership.objects.filter(user=world.owner).values_list("role", flat=True)) == {"org_admin"}
    assert Notification.objects.filter(user=admin, kind="tenant.transferred").exists()
    assert client.post(url, {"membership_id": str(world.admin_m.pk)}).status_code == 404  # n'est plus propriétaire
    assert client.delete("/api/v1/me", {"password": PASSWORD}).status_code == 204


def test_closing_a_tenant_makes_it_read_only(world):
    url = f"/api/v1/tenants/{world.tenant.pk}/close"
    assert api(world.admin_m.user).post(url).status_code == 404
    assert api(world.owner).post(url).json()["status"] == "closed"
    contacts = f"/api/v1/organizations/{world.org.pk}/contacts"
    assert api(world.owner).post(contacts, {"name": "Nouveau contact"}, **idem()).status_code == 403
    # Une organisation d'un espace fermé ne se réactive pas.
    reopen = api(world.owner).patch(f"/api/v1/organizations/{world.org.pk}", {"status": "active"})
    assert reopen.status_code == 403
    assert api(world.owner).get("/api/v1/organizations").json()["results"][0]["status"] == "archived"
    assert api(world.owner).post(url).status_code == 403  # déjà fermé
    assert api(world.owner).delete("/api/v1/me", {"password": PASSWORD}).status_code == 204


def test_account_deletion_closes_at_once_then_erases_after_30_days(world, django_capture_on_commit_callbacks):
    scott, email = world.scott, world.scott.email
    mission = make_mission(world, title="Captation")
    Comment.objects.create(mission=mission, author=scott, body="Présent.")
    api(scott).post("/api/v1/devices", {"platform": "ios", "token": "ExponentPushToken[s]"})
    api(scott).post("/api/v1/reminders", {"remind_at": future(days=3).isoformat(), "text": "Charger les batteries"})
    Conversation.objects.create(user=scott, organization=world.org, title="Privé")
    orgs.invite(world.owner, world.other_org.pk, email, "member")
    tokens = api().post("/api/v1/auth/token", {"email": email, "password": PASSWORD}).json()
    client = api(scott)

    assert client.delete("/api/v1/me", {}).status_code == 400
    assert client.delete("/api/v1/me", {"password": "mauvais"}).status_code == 400
    assert User.objects.get(pk=scott.pk).status == "active"
    with run(django_capture_on_commit_callbacks):
        assert client.delete("/api/v1/me", {"password": PASSWORD}).status_code == 204

    # Tout de suite : plus d'accès, plus de session, plus de push, missions signalées au demandeur.
    bearer = api()
    bearer.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert bearer.get("/api/v1/me").status_code == 401  # le jeton d'accès encore valide ne sert plus
    assert api().post("/api/v1/auth/token", {"email": email, "password": PASSWORD}).status_code == 401
    assert api().post("/api/v1/auth/refresh", {"refresh": tokens["refresh"]}).status_code == 401
    assert not Membership.objects.filter(user=scott, status="active").exists()
    assert not DeviceToken.objects.filter(user=scott).exists()
    assert not Reminder.objects.filter(user=scott, status="scheduled").exists()
    erasure = DataRequest.objects.get(user=scott, type="erasure")
    assert erasure.status == "pending" and timedelta(days=29) < erasure.due_at - timezone.now() <= timedelta(days=30)

    # Pendant 30 jours : l'export reste retirable par le lien envoyé, sans session.
    notifications.dispatch_outbox()
    closing = next(m for m in mail.outbox if m.to == [email] and "clôturé" in m.subject)
    token = link_from_mail(closing)
    link = api().post(f"/api/v1/me/export/{token}").json()
    assert json.loads(b"".join(api().get(link["url"]).streaming_content))["profil"]["email"] == email
    export_key = DataRequest.objects.get(user=scott, type="export").storage_key

    # Avant l'échéance la tâche quotidienne ne touche à rien ; après, elle efface. Rejouable.
    assert services.apply_retention()["accounts"] == 0 and User.objects.get(pk=scott.pk).email == email
    assert services.apply_retention(timezone.now() + timedelta(days=30, minutes=1))["accounts"] == 1
    assert services.apply_retention(timezone.now() + timedelta(days=31))["accounts"] == 0
    assert services.erase_account(scott.pk) == "skipped"

    # US-17 : plus aucune donnée personnelle, nulle part dans la base ni dans le stockage.
    dump = serializers.serialize("json", [o for m in _all_models() for o in m.objects.all()])
    assert email not in dump and "Scott" not in dump and "Charger les batteries" not in dump
    assert get_storage().size(export_key) is None and api().post(f"/api/v1/me/export/{token}").status_code == 404
    gone = User.objects.get(pk=scott.pk)
    assert (gone.status, gone.full_name, gone.has_usable_password()) == ("deleted", "", False)
    assert gone.email.endswith("@invalid") and not Invitation.objects.filter(email=email).exists()
    assert DataRequest.objects.get(pk=erasure.pk).status == "done"
    # Les missions restent à l'organisation, attribuées à « Utilisateur supprimé ».
    assert Mission.objects.filter(pk=mission.pk).exists()
    comments = api(world.owner).get(f"/api/v1/missions/{mission.pk}/comments").json()["results"]
    assert [(c["body"], c["author"]["full_name"]) for c in comments] == [("Présent.", "Utilisateur supprimé")]
    # L'adresse est de nouveau libre : la personne peut être réinvitée comme un nouveau compte.
    assert api().post("/api/v1/auth/password/reset", {"email": email}).status_code in (200, 202, 204)


def _all_models():
    from django.apps import apps

    return [m for m in apps.get_models() if m._meta.app_label not in ("contenttypes", "sessions")]


def test_an_active_account_is_never_erased(world):
    with pytest.raises(ValueError):
        services.erase_account(world.scott.pk)
    assert User.objects.get(pk=world.scott.pk).status == "active"


def test_retention_periods(world):
    old = timezone.now() - timedelta(days=366)
    stale = Conversation.objects.create(user=world.owner, organization=world.org)
    fresh = Conversation.objects.create(user=world.owner, organization=world.org)
    Conversation.objects.filter(pk=stale.pk).update(updated_at=old)
    AuditLog.objects.all().update(created_at=timezone.now())
    ancient = AuditLog.objects.first()
    AuditLog.objects.filter(pk=ancient.pk).update(created_at=old)
    orgs.invite(world.owner, world.org.pk, "ancien@example.test", "member")
    orgs.invite(world.owner, world.org.pk, "recent@example.test", "member")
    Invitation.objects.filter(email="ancien@example.test").update(expires_at=timezone.now() - timedelta(days=91))
    Invitation.objects.filter(email="recent@example.test").update(expires_at=timezone.now() - timedelta(days=30))
    mission = make_mission(world)
    for name, age in (("abandon.pdf", 2), ("encours.pdf", 0)):
        file = File.objects.create(
            organization=world.org, uploader=world.owner, name=name, mime="application/pdf", size=3,
            storage_key=f"org/x/{name}",
        )  # fmt: skip
        Attachment.objects.create(file=file, mission=mission)
        File.objects.filter(pk=file.pk).update(created_at=timezone.now() - timedelta(days=age))
    before = AuditLog.objects.count()
    done = services.apply_retention()
    assert (done["conversations"] >= 1, done["audit"], done["invitations"], done["uploads"] >= 1) == (True, 1, 1, True)
    assert list(Conversation.objects.values_list("pk", flat=True)) == [fresh.pk]
    assert AuditLog.objects.count() == before - 1
    assert list(Invitation.objects.values_list("email", flat=True)) == ["recent@example.test"]
    assert list(File.objects.values_list("name", flat=True)) == ["encours.pdf"]
