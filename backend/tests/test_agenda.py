"""Cahier 6.5 : événements, conflits (US-15), visibilité, rappels (US-09)."""

from datetime import timedelta

import pytest

from apps.agenda import services as agenda
from apps.agenda.models import Availability
from apps.notifications.models import Notification

from .conftest import api, at, idem
from .helpers import make_event

pytestmark = pytest.mark.django_db
START = at(2030, 5, 20, 12)


def post_event(client, world, start=START, hours=3, **extra):
    body = {
        "organization_id": str(world.org.pk),
        "title": "Réunion",
        "start_at": start.isoformat(),
        "end_at": (start + timedelta(hours=hours)).isoformat(),
        "timezone": "Europe/Brussels",
        "visibility": "organization",
        **extra,
    }
    return client.post("/api/v1/events", body, **idem())


def test_us15_overlap_is_a_warning_with_a_suggested_slot(world):
    first = make_event(world, start=START)
    response = post_event(api(world.owner), world, start=START + timedelta(hours=1))
    assert response.status_code == 201  # un conflit est un avertissement : le choix est maintenu
    body = response.json()
    assert [c["event_id"] for c in body["conflicts"]] == [str(first.pk)]
    # Créneau proposé : même durée, sans conflit dans NYSAS, juste après l'événement existant.
    assert body["suggested_slot"]["start_at"] == "2030-05-20T15:00:00Z"
    assert body["suggested_slot"]["end_at"] == "2030-05-20T18:00:00Z"


def test_back_to_back_events_do_not_conflict(world):
    make_event(world, start=START, hours=3)
    body = post_event(api(world.owner), world, start=START + timedelta(hours=3)).json()
    assert body["conflicts"] == [] and body["suggested_slot"] is None


def test_private_event_of_someone_else_shows_as_busy_only(world):
    private = agenda.create_event(
        world.member_m.user,
        {"title": "Rendez-vous médical", "start_at": START, "end_at": START + timedelta(hours=1),
         "timezone": "Europe/Brussels", "location": "Clinique"},
    )[0]  # fmt: skip
    owner = api(world.owner)
    assert owner.get(f"/api/v1/events/{private.pk}").status_code == 404
    listed = owner.get(f"/api/v1/events?from={START.isoformat().replace('+00:00', 'Z')}").json()["results"]
    assert str(private.pk) not in [e["id"] for e in listed]
    response = post_event(owner, world, participants=[{"membership_id": str(world.member_m.pk)}])
    conflict = response.json()["conflicts"][0]
    assert conflict == {
        "user_id": str(world.member_m.user.pk), "start_at": "2030-05-20T12:00:00Z", "end_at": "2030-05-20T13:00:00Z",
        "busy": True,
    }  # fmt: skip
    assert "Rendez-vous" not in response.content.decode() and "Clinique" not in response.content.decode()


def test_availability_lists_busy_slots_without_detail(world):
    make_event(world, start=START, participants=[{"membership_id": world.member_m.pk}])
    Availability.objects.create(
        membership=world.member_m, start_at=START + timedelta(hours=5), end_at=START + timedelta(hours=6), kind="busy"
    )
    url = f"/api/v1/availability?membership_ids={world.member_m.pk}&from=2030-05-20T00:00:00Z&to=2030-05-21T00:00:00Z"
    busy = api(world.lead_m.user).get(url).json()["busy"]
    assert [set(slot) for slot in busy] == [{"membership_id", "start_at", "end_at"}] * 2
    assert api(world.outsider_ext_m.user).get(url).status_code == 404  # annuaire invisible pour un prestataire


def test_event_visibility_by_role(world):
    org_event = make_event(world, start=START)
    restricted = make_event(
        world, start=START + timedelta(days=1), visibility="participants",
        participants=[{"membership_id": world.member_m.pk}],
    )  # fmt: skip

    def sees(membership, event):
        return api(membership.user).get(f"/api/v1/events/{event.pk}").status_code == 200

    assert sees(world.member2_m, org_event) and not sees(world.scott_m, org_event)
    assert sees(world.member_m, restricted) and sees(world.admin_m, restricted)
    assert not sees(world.member2_m, restricted) and not sees(world.lead_m, restricted)
    assert Notification.objects.filter(user=world.member_m.user, kind="event.invitation").count() == 1


def test_event_update_needs_current_version_and_rights(world):
    event = make_event(world, start=START)
    url = f"/api/v1/events/{event.pk}"
    assert api(world.member_m.user).patch(url, {"title": "X", "version": 1}).status_code == 403
    assert api(world.owner).patch(url, {"title": "X"}).status_code == 400
    ok = api(world.owner).patch(url, {"title": "Conférence annuelle", "version": 1})
    assert ok.status_code == 200 and ok.json()["event"]["version"] == 2
    stale = api(world.admin_m.user).patch(url, {"title": "Y", "version": 1})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert stale.json()["error"]["fields"] == {"current_version": 2}
    bad = api(world.owner).patch(url, {"end_at": (START - timedelta(hours=1)).isoformat(), "version": 2})
    assert bad.status_code == 400


def test_participant_answers_for_themselves_only(world):
    event = make_event(world, start=START, participants=[{"membership_id": world.member_m.pk}])
    url = f"/api/v1/events/{event.pk}/responses"
    assert api(world.member2_m.user).post(url, {"response": "accepted"}, **idem()).status_code == 403
    assert api(world.member_m.user).post(url, {"response": "declined"}, **idem()).json()["response"] == "declined"
    # Une invitation refusée ne bloque plus le créneau.
    assert post_event(api(world.member_m.user), world).status_code == 403  # event.create non accordé
    conflicts = agenda.find_conflicts(world.owner, {world.member_m.user.pk}, START, START + timedelta(hours=1))
    assert conflicts == []


def test_us09_reminder_api_and_ownership(world):
    event = make_event(world, start=START)
    owner = api(world.owner)
    created = owner.post("/api/v1/reminders", {"event_id": str(event.pk), "day_before_time": "18:00"}, **idem())
    assert created.status_code == 201 and created.json()["remind_at"] == "2030-05-19T16:00:00Z"
    reminder_id = created.json()["id"]
    assert owner.post("/api/v1/reminders", {"offset_minutes": 30}, **idem()).status_code == 400
    other = api(world.admin_m.user)
    assert other.delete(f"/api/v1/reminders/{reminder_id}").status_code == 404
    assert other.get("/api/v1/reminders").json()["results"] == []
    moved = owner.patch(f"/api/v1/reminders/{reminder_id}", {"remind_at": "2030-05-19T08:00:00Z"})
    assert moved.json()["day_before_time"] is None
    assert owner.delete(f"/api/v1/reminders/{reminder_id}").status_code == 204
    assert owner.get("/api/v1/reminders").json()["results"] == []
