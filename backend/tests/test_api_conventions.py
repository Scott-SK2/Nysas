"""Cahier 7.1, 7.2 : format d'erreur, corrélation, idempotence, pagination, contrat OpenAPI."""

import uuid

import pytest

from apps.audit.models import AuditLog
from apps.missions.models import Mission

from .conftest import api, idem
from .helpers import make_mission

pytestmark = pytest.mark.django_db


def test_error_format_and_correlation_id(world):
    correlation = str(uuid.uuid4())
    response = api().get("/api/v1/missions", HTTP_X_CORRELATION_ID=correlation)
    assert response.status_code == 401 and response["X-Correlation-Id"] == correlation
    assert response.json() == {
        "error": {
            "code": "NOT_AUTHENTICATED", "message": "Authentification requise.", "fields": {},
            "correlation_id": correlation,
        }
    }  # fmt: skip
    missing = api(world.owner).get(f"/api/v1/missions/{uuid.uuid4()}")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND"
    assert api().get("/api/v1/nulle-part").json()["error"]["code"] == "NOT_FOUND"
    invalid = api(world.owner).post("/api/v1/missions", {"organization_id": str(world.org.pk)}, **idem())
    assert invalid.status_code == 400 and invalid.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "title" in invalid.json()["error"]["fields"]


def test_correlation_id_reaches_the_audit_log(world):
    correlation = str(uuid.uuid4())
    body = {"organization_id": str(world.org.pk), "title": "Captation"}
    created = api(world.owner).post("/api/v1/missions", body, HTTP_X_CORRELATION_ID=correlation, **idem())
    entry = AuditLog.objects.get(action="mission.create", object_id=created.json()["id"])
    assert (entry.correlation_id, entry.via, entry.actor_id) == (correlation, "ui", world.owner.pk)


def test_idempotency_key_is_mandatory_and_replays(world):
    client = api(world.owner)
    body = {"organization_id": str(world.org.pk), "title": "Captation"}
    assert client.post("/api/v1/missions", body).status_code == 400
    key = {"HTTP_IDEMPOTENCY_KEY": "cle-1"}
    first = client.post("/api/v1/missions", body, **key)
    second = client.post("/api/v1/missions", body, **key)
    assert first.status_code == second.status_code == 201 and first.json() == second.json()
    assert Mission.objects.count() == 1
    different = client.post("/api/v1/missions", {**body, "title": "Autre"}, **key)
    assert different.status_code == 422 and different.json()["error"]["code"] == "IDEMPOTENCY_MISMATCH"
    # La clé est propre à l'utilisateur.
    assert api(world.admin_m.user).post("/api/v1/missions", body, **key).status_code == 201
    assert Mission.objects.count() == 2


def test_failed_request_is_not_stored_under_its_key(world):
    client = api(world.member_m.user)
    key = {"HTTP_IDEMPOTENCY_KEY": "cle-2"}
    body = {"organization_id": str(world.org.pk), "title": "Captation"}
    assert client.post("/api/v1/missions", body, **key).status_code == 403
    api(world.owner).put(f"/api/v1/memberships/{world.member_m.pk}/capabilities", {"capabilities": ["mission.create"]})
    assert client.post("/api/v1/missions", body, **key).status_code == 201


def test_cursor_pagination(world):
    for _ in range(3):
        make_mission(world)
    client = api(world.owner)
    page = client.get("/api/v1/missions?limit=2").json()
    assert len(page["results"]) == 2 and "cursor=" in page["next"]
    rest = client.get(page["next"]).json()
    assert len(rest["results"]) == 1 and rest["next"] is None
    assert len(client.get("/api/v1/missions?limit=1000").json()["results"]) == 3  # plafonné à 100, pas d'erreur


def test_state_cannot_be_patched(world):
    mission = make_mission(world)
    response = api(world.owner).patch(f"/api/v1/missions/{mission.pk}", {"state": "done", "version": mission.version})
    assert response.status_code == 400
    assert Mission.objects.get(pk=mission.pk).state == "awaiting_response"


def test_openapi_contract_is_generated_without_warnings(world, capsys):
    from drf_spectacular.drainage import GENERATOR_STATS
    from drf_spectacular.generators import SchemaGenerator

    GENERATOR_STATS.reset()
    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert "/api/v1/missions/{mission_id}/transitions" in schema["paths"]
    assert not GENERATOR_STATS._error_cache and not GENERATOR_STATS._warn_cache, (
        GENERATOR_STATS._error_cache, GENERATOR_STATS._warn_cache,
    )  # fmt: skip
