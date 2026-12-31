"""Cahier 14.1, tests d'isolation. Échec bloquant.

Pour chaque route et chaque méthode : un utilisateur d'une autre organisation, un d'un autre tenant, un membre
révoqué et un prestataire non affecté. Résultat attendu : 404 ou 403. Une liste propre à l'utilisateur peut
répondre 200, à condition de ne rien contenir du client. Les routes sont lues dans la configuration des URL :
une route ajoutée sans entrée ici fait échouer le test.
"""

import json

import pytest
from django.urls import URLPattern, URLResolver, get_resolver

from apps.agenda import services as agenda
from apps.agenda.models import Availability
from apps.assistant import services as assistant
from apps.assistant.llm import ScriptedProvider, call
from apps.files.models import Attachment, File
from apps.missions import services as missions
from apps.notifications.models import DeviceToken, Notification
from apps.organizations import services as orgs
from apps.organizations.models import Contact

from .conftest import add_member, api, future, idem
from .helpers import advance, lead_assignment, make_event, make_mission

pytestmark = pytest.mark.django_db

PREFIX = "api/v1/"
# Routes sans contenu métier d'un client : authentification, profil, contrat OpenAPI.
NOT_TENANT_SCOPED = {
    "auth/token", "auth/refresh", "auth/logout", "auth/mfa/enroll", "auth/mfa/verify", "auth/password/reset",
    "auth/password/confirm", "me", "schema", "invitations/<str:token>/accept",
    # Données propres à la personne connectée, sans objet d'organisation dans la route.
    "me/preferences", "me/export", "devices",
    # Accès par jeton signé ou haché, sans session (tests dédiés : test_files, test_privacy).
    "me/export/<str:token>", "files/local/<str:token>",
    # Corps multipart : contrôles d'accès vérifiés dans test_dictation.
    "assistant/transcriptions",
}  # fmt: skip
ACTORS = ["other_org", "other_tenant", "revoked", "unassigned_external"]
# Un prestataire reste membre : il peut déclarer ses propres disponibilités.
ALLOWED = {("availability", "post", "unassigned_external")}


def api_routes(resolver=None, prefix=""):
    for entry in (resolver or get_resolver()).url_patterns:
        route = prefix + str(entry.pattern)
        if isinstance(entry, URLResolver):
            yield from api_routes(entry, route)
        elif isinstance(entry, URLPattern) and route.startswith(PREFIX):
            view = entry.callback.view_class
            methods = [m for m in ("get", "post", "put", "patch", "delete") if hasattr(view, m)]
            yield route[len(PREFIX) :], methods


ROUTES = [(r, m) for r, methods in api_routes() for m in methods if r not in NOT_TENANT_SCOPED]


class Scene:
    """Un client avec de l'activité, et les quatre intrus."""

    def __init__(self, world):
        w = self.world = world
        revoked_m = add_member(w.org, "member", "Revoque")
        TeamMemberLink = w.team.members.model
        TeamMemberLink.objects.create(team=w.team, membership=revoked_m)
        self.event = make_event(w, participants=[{"membership_id": revoked_m.pk}])
        self.mission = advance(w, make_mission(w, event=self.event), "confirmed")
        self.secondary = missions.add_assignment(w.owner, self.mission.pk, membership_id=revoked_m.pk)
        self.assignment = lead_assignment(self.mission)
        self.comment = missions.add_comment(w.owner, self.mission.pk, "Commentaire confidentiel")
        self.task = missions.add_task(w.owner, self.mission.pk, {"title": "Repérage confidentiel"})
        self.project = missions.create_project(w.owner, w.org.pk, {"name": "Projet confidentiel"})
        self.invitation = orgs.invite(w.owner, w.org.pk, "invite@example.test", "member")
        self.contact = Contact.objects.create(organization=w.org, name="Contact confidentiel")
        self.reminder = agenda.create_reminder(w.owner, {"event_id": self.event.pk, "offset_minutes": 60})
        self.notification = Notification.objects.filter(user=w.owner).first()
        self.availability = Availability.objects.create(
            membership=w.member_m, start_at=future(1), end_at=future(1, 2), kind="busy"
        )
        proposal = assistant.handle_message(
            w.owner, w.org.pk, None, "Réunion confidentielle",
            provider=ScriptedProvider(call(("create_event", {
                "title": "Réunion confidentielle", "start_at": future(50).isoformat(),
                "end_at": future(50, 1).isoformat(),
            }))),
        )  # fmt: skip
        self.file = File.objects.create(
            organization=w.org, uploader=w.owner, name="brief confidentiel.pdf", mime="application/pdf", size=10,
            storage_key=f"org/{w.org.pk}/isolation", scan_status="clean", uploaded_at=future(-1),
        )  # fmt: skip
        Attachment.objects.create(file=self.file, mission=self.mission)
        self.device = DeviceToken.objects.create(
            user=w.owner, platform="ios", token="ExponentPushToken[isolation]", last_seen_at=future(-1)
        )
        orgs.revoke_membership(w.owner, revoked_m.pk)
        self.users = {
            "other_org": w.other_org_member_m.user,
            "other_tenant": w.stranger,
            "revoked": revoked_m.user,
            "unassigned_external": w.outsider_ext_m.user,
        }
        self.ids = {
            "organization_id": w.org.pk,
            "membership_id": w.member_m.pk,
            "team_id": w.team.pk,
            "invitation_id": self.invitation.pk,
            "event_id": self.event.pk,
            "mission_id": self.mission.pk,
            "assignment_id": self.assignment.pk,
            "task_id": self.task.pk,
            "project_id": self.project.pk,
            "reminder_id": self.reminder.pk,
            "notification_id": self.notification.pk,
            "availability_id": self.availability.pk,
            "action_id": proposal["actions"][0]["id"],
            "conversation_id": proposal["conversation_id"],
            "file_id": self.file.pk,
            "device_id": self.device.pk,
            "tenant_id": w.tenant.pk,
        }
        org, start = str(w.org.pk), future(40)
        self.bodies = {
            ("organizations", "post"): {"name": "Intrusion", "tenant_id": str(w.tenant.pk)},
            ("organizations/<uuid:organization_id>", "patch"): {"name": "Intrusion"},
            ("memberships/<uuid:membership_id>", "patch"): {"role": "team_lead"},
            ("memberships/<uuid:membership_id>/capabilities", "put"): {"capabilities": ["mission.create"]},
            ("organizations/<uuid:organization_id>/invitations", "post"): {"email": "x@example.test", "role": "member"},
            ("organizations/<uuid:organization_id>/teams", "post"): {"name": "Intrusion"},
            ("teams/<uuid:team_id>", "patch"): {"name": "Intrusion"},
            ("teams/<uuid:team_id>/members/<uuid:membership_id>", "put"): {"is_lead": True},
            ("organizations/<uuid:organization_id>/contacts", "post"): {"name": "Intrus"},
            ("organizations/<uuid:organization_id>/projects", "post"): {"name": "Intrusion"},
            ("projects/<uuid:project_id>", "patch"): {"name": "Intrusion"},
            ("events", "post"): {
                "organization_id": org, "title": "Intrusion", "start_at": start.isoformat(),
                "end_at": future(40, 1).isoformat(),
            },
            ("events/<uuid:event_id>", "patch"): {"title": "Intrusion", "version": self.event.version},
            ("events/<uuid:event_id>/cancel", "post"): {},
            ("events/<uuid:event_id>/responses", "post"): {"response": "accepted"},
            ("availability", "post"): {
                "organization_id": org, "start_at": start.isoformat(), "end_at": future(40, 1).isoformat(),
                "kind": "busy",
            },
            ("reminders", "post"): {"event_id": str(self.event.pk), "offset_minutes": 30},
            ("reminders/<uuid:reminder_id>", "patch"): {"text": "Intrusion"},
            ("missions", "post"): {"organization_id": org, "title": "Intrusion"},
            ("missions/<uuid:mission_id>", "patch"): {"title": "Intrusion", "version": self.mission.version},
            ("missions/<uuid:mission_id>/transitions", "post"): {"to": "cancelled", "version": self.mission.version},
            ("missions/<uuid:mission_id>/assignments", "post"): {"membership_id": str(w.member2_m.pk)},
            ("missions/<uuid:mission_id>/comments", "post"): {"body": "Intrusion"},
            ("missions/<uuid:mission_id>/tasks", "post"): {"title": "Intrusion"},
            ("assignments/<uuid:assignment_id>/responses", "post"): {"response": "accepted"},
            ("tasks/<uuid:task_id>", "patch"): {"done": True},
            ("assistant/messages", "post"): {"organization_id": org, "text": "Liste les missions"},
            ("assistant/actions/<uuid:action_id>/decision", "post"): {
                "decision": "approve", "args_hash": proposal["group"]["args_hash"],
            },
            ("files", "post"): {
                "name": "intrusion.pdf", "mime": "application/pdf", "size": 10, "mission_id": str(self.mission.pk),
            },
            ("files/<uuid:file_id>/complete", "post"): {},
            ("tenants/<uuid:tenant_id>/transfer", "post"): {"membership_id": str(w.admin_m.pk)},
            ("tenants/<uuid:tenant_id>/close", "post"): {},
            ("assistant/profile", "put"): {
                "rules": [{"organization_id": org, "tool": "schedule_reminder", "auto_execute": True}]
            },
        }  # fmt: skip
        self.queries = {
            "availability": f"?membership_ids={w.member_m.pk}&from={start:%Y-%m-%d}T00:00:00Z"
            f"&to={start:%Y-%m-%d}T23:00:00Z"
        }
        # Rien de ceci ne doit apparaître dans une réponse faite à un intrus.
        self.secrets = [
            "Captation", "Conférence", "Bruxelles", "confidentiel", "Communication", "Genius Harmony",
            "invite@example.test", *(str(v) for k, v in self.ids.items() if k not in ("organization_id", "tenant_id")),
            *(u.email for u in (w.owner, w.admin_m.user, w.member_m.user, w.scott)),
        ]  # fmt: skip

    def path(self, route):
        path = route
        for name, value in self.ids.items():
            path = path.replace(f"<uuid:{name}>", str(value))
        assert "<" not in path, f"paramètre de route sans objet de test : {route}"
        return f"/{PREFIX}{path}"


@pytest.fixture
def scene(world):
    return Scene(world)


def test_route_table_is_complete():
    assert len(ROUTES) > 50
    assert {r for r, _ in api_routes()} >= NOT_TENANT_SCOPED


@pytest.mark.parametrize("route,method", ROUTES)
def test_intruders_get_nothing(scene, route, method):
    body = scene.bodies.get((route, method), {})
    if method in ("post", "put", "patch") and (route, method) not in scene.bodies:
        assert route.endswith("/read"), f"corps de test manquant pour {method.upper()} {route}"
    for actor in ACTORS:
        client = api(scene.users[actor])
        path = scene.path(route) + (scene.queries.get(route, "") if method == "get" else "")
        if method == "get":
            response = client.get(path)
        elif method == "delete":
            response = client.delete(path)
        else:
            response = getattr(client, method)(path, body, format="json", **idem())
        label = f"{method.upper()} {route} en tant que {actor} -> {response.status_code}"
        if (route, method, actor) in ALLOWED:
            assert response.status_code < 300, label
            continue
        if response.status_code == 200 and method == "get":
            text = json.dumps(response.json(), ensure_ascii=False)
            leaked = [s for s in scene.secrets if s in text]
            assert not leaked, f"{label} : fuite de {leaked}"
        else:
            assert response.status_code in (403, 404), label


def test_scene_is_untouched_by_intruders(scene):
    """Contre-épreuve : après toutes les tentatives d'écriture, l'état du client n'a pas bougé."""
    before = (scene.mission.version, scene.event.version)
    for route, method in ROUTES:
        if method == "get":
            continue
        for actor in ACTORS:
            if (route, method, actor) in ALLOWED:
                continue
            client = api(scene.users[actor])
            path = scene.path(route)
            if method == "delete":
                client.delete(path)
            else:
                getattr(client, method)(path, scene.bodies.get((route, method), {}), format="json", **idem())
    scene.mission.refresh_from_db()
    scene.event.refresh_from_db()
    assert (scene.mission.version, scene.event.version) == before
    assert scene.mission.state == "confirmed" and scene.event.status == "scheduled"
    assert scene.world.org.teams.count() == 2 and scene.world.org.missions.count() == 1
    assert scene.world.org.events.count() == 1  # la proposition de l'assistant n'a pas été exécutée par un intrus
    scene.world.member_m.refresh_from_db()
    assert (scene.world.member_m.role, scene.world.member_m.status) == ("member", "active")


def test_legitimate_users_do_get_through(scene):
    """Garde-fou du test lui-même : les mêmes routes répondent bien aux ayants droit."""
    w = scene.world
    owner, scott = api(w.owner), api(w.scott)
    for route in ("missions/<uuid:mission_id>", "events/<uuid:event_id>", "missions/<uuid:mission_id>/comments"):
        assert owner.get(scene.path(route)).status_code == 200
        assert scott.get(scene.path(route)).status_code == 200
    assert owner.get(scene.path("organizations/<uuid:organization_id>/audit")).status_code == 200
    assert scott.get(scene.path("organizations/<uuid:organization_id>/audit")).status_code == 403
