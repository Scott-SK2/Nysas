"""Cahier 14.1, concurrence : acceptations, modifications, rappels et requêtes rejouées en simultané."""

import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.agenda import services as agenda
from apps.agenda.models import Reminder
from apps.missions import services as missions
from apps.missions.models import Mission
from apps.notifications.models import Notification
from common.errors import AlreadyTaken, VersionConflict

from .conftest import World, api, future
from .helpers import lead_assignment, make_mission

pytestmark = pytest.mark.django_db(transaction=True)


def race(*calls):
    """Lance les appels au même instant, chacun sur sa connexion ; renvoie résultats ou exceptions."""
    barrier = threading.Barrier(len(calls))
    results = [None] * len(calls)

    def run(index, call):
        try:
            barrier.wait(timeout=10)
            results[index] = call()
        except Exception as exc:  # noqa: BLE001
            results[index] = exc
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


@pytest.fixture
def world(transactional_db):
    return World()


def test_two_simultaneous_acceptances_of_a_team_request(world):
    mission = make_mission(world, target="team")
    a = lead_assignment(mission)
    results = race(
        lambda: missions.respond(world.member_m.user, a.pk, "accepted"),
        lambda: missions.respond(world.member2_m.user, a.pk, "accepted"),
    )
    assert sorted(type(r).__name__ for r in results) == ["AlreadyTaken", "MissionAssignment"]
    assert isinstance(next(r for r in results if isinstance(r, Exception)), AlreadyTaken)
    mission.refresh_from_db()
    winner = next(r for r in results if not isinstance(r, Exception))
    assert (mission.state, mission.lead_membership_id) == ("confirmed", winner.responded_by_id)
    assert Notification.objects.filter(user=world.owner, kind="assignment.accepted").count() == 1


def test_two_updates_of_the_same_version(world):
    mission = make_mission(world)
    results = race(
        lambda: missions.update_mission(world.owner, mission.pk, {"title": "A"}, mission.version),
        lambda: missions.update_mission(world.admin_m.user, mission.pk, {"title": "B"}, mission.version),
    )
    assert sorted(type(r).__name__ for r in results) == ["Mission", "VersionConflict"]
    assert isinstance(next(r for r in results if isinstance(r, Exception)), VersionConflict)
    assert Mission.objects.get(pk=mission.pk).version == mission.version + 1


def test_two_workers_on_the_same_reminder(world):
    reminder = agenda.create_reminder(world.owner, {"text": "Rappel", "remind_at": future(1)})
    Reminder.objects.filter(pk=reminder.pk).update(remind_at=timezone.now() - timedelta(minutes=1))
    results = race(agenda.send_due_reminders, agenda.send_due_reminders, agenda.send_due_reminders)
    assert sorted(results) == [0, 0, 1]
    assert Notification.objects.filter(user=world.owner, kind="reminder.due").count() == 1


def test_two_workers_on_the_same_deadline(world):
    a = lead_assignment(make_mission(world))
    type(a).objects.filter(pk=a.pk).update(
        sent_at=a.sent_at - timedelta(hours=80), due_at=a.due_at - timedelta(hours=80)
    )
    results = race(missions.process_response_deadlines, missions.process_response_deadlines)
    assert sum(r["expired"] for r in results) == 1
    assert Notification.objects.filter(user=world.owner, kind="assignment.expired").count() == 1


def test_same_request_sent_twice_at_once_runs_once(world):
    body = {"organization_id": str(world.org.pk), "title": "Captation"}

    def post():
        return api(world.owner).post("/api/v1/missions", body, HTTP_IDEMPOTENCY_KEY="double-appui")

    first, second = race(post, post)
    assert first.status_code == second.status_code == 201 and first.json()["id"] == second.json()["id"]
    assert Mission.objects.count() == 1
