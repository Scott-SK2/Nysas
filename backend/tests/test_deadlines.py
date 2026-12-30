"""Cahier 6.4 (délais, relances) et 6.5 (rappels, changement d'heure)."""

from datetime import time, timedelta

import pytest
from django.utils import timezone

from apps.agenda import services as agenda
from apps.agenda.models import Reminder
from apps.missions import services as missions
from apps.missions.models import MissionAssignment
from apps.notifications.models import Notification
from common.time import day_before_at

from .conftest import at, future
from .helpers import lead_assignment, make_event, make_mission

pytestmark = pytest.mark.django_db


def test_default_delay_is_72h(world):
    a = lead_assignment(make_mission(world))
    assert a.due_at - a.sent_at == timedelta(hours=72)


def test_delay_never_exceeds_event_start(world):
    event = make_event(world, start=future(days=1))
    a = lead_assignment(make_mission(world, event=event))
    assert a.due_at == event.start_at


def test_explicit_response_due_at_is_used(world):
    due = future(days=10)
    a = lead_assignment(make_mission(world, response_due_at=due))
    assert a.due_at == due


@pytest.mark.parametrize("delay_hours,expected_hours", [(72, 24), (48, 24), (47, 23.5), (10, 5), (2, 1)])
def test_nudge_time(delay_hours, expected_hours):
    sent = at(2027, 5, 1, 8)
    assert missions.nudge_time(sent, sent + timedelta(hours=delay_hours)) == sent + timedelta(hours=expected_hours)


def rewind(assignment, hours):
    """Simule le temps écoulé en reculant l'envoi et l'échéance."""
    MissionAssignment.objects.filter(pk=assignment.pk).update(
        sent_at=assignment.sent_at - timedelta(hours=hours), due_at=assignment.due_at - timedelta(hours=hours)
    )


def test_nudge_once_then_expire(world):
    a = lead_assignment(make_mission(world))
    assert missions.process_response_deadlines() == {"nudged": 0, "expired": 0}
    rewind(a, 25)
    assert missions.process_response_deadlines() == {"nudged": 1, "expired": 0}
    assert missions.process_response_deadlines() == {"nudged": 0, "expired": 0}  # relance unique, tâche rejouable
    assert Notification.objects.filter(user=world.scott, kind="assignment.nudge").count() == 1
    a.refresh_from_db()
    rewind(a, 48)
    assert missions.process_response_deadlines() == {"nudged": 0, "expired": 1}
    assert missions.process_response_deadlines() == {"nudged": 0, "expired": 0}
    a.refresh_from_db()
    assert a.response == "expired"
    assert Notification.objects.filter(user=world.owner, kind="assignment.expired").count() == 1
    # Une réponse tardive reste possible tant que la mission attend.
    missions.respond(world.scott, a.pk, "accepted")
    assert a.mission.__class__.objects.get(pk=a.mission_id).state == "confirmed"


def test_no_nudge_after_answer_or_cancellation(world):
    answered = lead_assignment(make_mission(world))
    missions.respond(world.scott, answered.pk, "declined")
    cancelled_mission = make_mission(world)
    cancelled = lead_assignment(cancelled_mission)
    missions.transition(world.owner, cancelled_mission.pk, "cancelled", version=cancelled_mission.version)
    for a in (answered, cancelled):
        a.refresh_from_db()
        rewind(a, 100)
    assert missions.process_response_deadlines() == {"nudged": 0, "expired": 0}


def test_important_change_restarts_the_delay(world):
    mission = make_mission(world)
    a = lead_assignment(mission)
    rewind(a, 25)
    missions.process_response_deadlines()
    missions.update_mission(world.owner, mission.pk, {"location": "Namur"}, mission.version)
    a.refresh_from_db()
    assert a.nudged_at is None and a.due_at - a.sent_at == timedelta(hours=72)
    assert timezone.now() - a.sent_at < timedelta(minutes=1)


def test_due_soon_and_overdue_flags_are_sent_once(world):
    from .helpers import advance

    soon = advance(world, make_mission(world, due_at=future(days=0, hours=5)), "in_progress")
    late = advance(world, make_mission(world, due_at=future(days=0, hours=5)), "in_progress")
    type(late).objects.filter(pk=late.pk).update(due_at=timezone.now() - timedelta(hours=1))
    missions.flag_due_missions()
    missions.flag_due_missions()
    assert Notification.objects.filter(user=world.scott, kind="mission.due_soon", object_id=soon.pk).count() == 1
    assert Notification.objects.filter(kind="mission.overdue", object_id=late.pk).count() == 2  # responsable, demandeur


# --- Changements d'heure (Europe/Brussels : 28 mars et 31 octobre 2027) --------------------------------------


@pytest.mark.parametrize(
    "start,expected",
    [
        (at(2027, 3, 28, 12), at(2027, 3, 27, 17)),  # événement en heure d'été, veille encore en heure d'hiver
        (at(2027, 3, 29, 12), at(2027, 3, 28, 16)),
        (at(2027, 10, 31, 13), at(2027, 10, 30, 16)),  # événement en heure d'hiver, veille encore en heure d'été
        (at(2027, 11, 1, 13), at(2027, 10, 31, 17)),
        (at(2027, 5, 20, 12), at(2027, 5, 19, 16)),  # scénario de référence : 20 mai 14h, rappel le 19 à 18h
    ],
)
def test_day_before_at_18h_local(start, expected):
    assert day_before_at(start, "Europe/Brussels", time(18, 0)) == expected


def test_reminder_sent_once_even_when_task_reruns(world):
    reminder = agenda.create_reminder(world.owner, {"text": "Appeler le traiteur", "remind_at": future(1)})
    assert agenda.send_due_reminders() == 0
    Reminder.objects.filter(pk=reminder.pk).update(remind_at=timezone.now() - timedelta(minutes=1))
    assert agenda.send_due_reminders() == 1
    assert agenda.send_due_reminders() == 0
    note = Notification.objects.get(user=world.owner, kind="reminder.due")
    assert note.payload["late"] is False
    # Même si l'état du rappel était perdu (worker interrompu), la clé de déduplication empêche un second envoi.
    Reminder.objects.filter(pk=reminder.pk).update(status="scheduled")
    agenda.send_due_reminders()
    assert Notification.objects.filter(user=world.owner, kind="reminder.due").count() == 1


def test_cancelled_reminder_is_never_sent(world):
    reminder = agenda.create_reminder(world.owner, {"text": "x", "remind_at": future(1)})
    agenda.cancel_reminder(world.owner, reminder.pk)
    Reminder.objects.filter(pk=reminder.pk).update(remind_at=timezone.now() - timedelta(minutes=1))
    assert agenda.send_due_reminders() == 0
    assert not Notification.objects.filter(kind="reminder.due").exists()


def test_reminder_missed_by_more_than_2h_is_marked_late(world):
    reminder = agenda.create_reminder(world.owner, {"text": "x", "remind_at": future(1)})
    Reminder.objects.filter(pk=reminder.pk).update(remind_at=timezone.now() - timedelta(hours=3))
    agenda.send_due_reminders()
    assert Notification.objects.get(kind="reminder.due").payload["late"] is True
