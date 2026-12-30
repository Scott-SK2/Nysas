"""Cahier 6.1 : toutes les transitions, y compris les interdites."""

import itertools

import pytest

from apps.missions import services as missions
from apps.missions.models import Mission, State
from apps.notifications.models import Notification
from common.errors import Forbidden, InvalidTransition, ValidationFailed, VersionConflict

from .helpers import advance, lead_assignment, make_mission

pytestmark = pytest.mark.django_db

# (de, vers) -> acteur autorisé, tel que le fixe le tableau 6.1.
ALLOWED = {
    ("draft", "awaiting_response"): "owner",
    ("confirmed", "in_progress"): "scott",
    ("in_progress", "blocked"): "scott",
    ("blocked", "in_progress"): "scott",
    ("in_progress", "in_review"): "scott",
    ("in_review", "done"): "owner",
    ("in_review", "in_progress"): "owner",
    ("done", "in_progress"): "owner",
    **{
        (s, "cancelled"): "owner"
        for s in ("draft", "awaiting_response", "confirmed", "in_progress", "blocked", "in_review")
    },
}


def in_state(world, state):
    if state == "draft":
        return make_mission(world, send=False)
    return advance(world, make_mission(world), state)


@pytest.mark.parametrize("origin,to", list(itertools.product(State.values, State.values)))
def test_every_transition(world, origin, to):
    mission = in_state(world, origin)
    assert mission.state == origin
    actors = {"owner": world.owner, "scott": world.scott}
    if (origin, to) in ALLOWED:
        actor = actors[ALLOWED[(origin, to)]]
        result = missions.transition(actor, mission.pk, to, reason="Motif", version=mission.version)
        assert result.state == to
        assert result.version == mission.version + 1
    else:
        # Refusée pour tous, y compris les transitions réservées au système.
        # (Un brouillon est invisible du prestataire : on l'essaie avec l'administrateur.)
        refused_for = [world.owner, world.admin_m.user if origin == "draft" else world.scott]
        for actor in refused_for:
            with pytest.raises(InvalidTransition):
                missions.transition(actor, mission.pk, to, reason="Motif", version=mission.version)
        assert Mission.objects.get(pk=mission.pk).state == origin


@pytest.mark.parametrize(
    "origin,to,actor",
    [
        ("draft", "awaiting_response", "admin"),  # seul le demandeur envoie
        ("confirmed", "in_progress", "owner"),  # seul le responsable démarre
        ("in_progress", "blocked", "owner"),
        ("in_progress", "in_review", "owner"),
        ("in_review", "done", "scott"),  # le responsable ne valide pas son propre travail
        ("in_review", "in_progress", "scott"),
        ("done", "in_progress", "scott"),
        ("done", "in_progress", "admin"),
        ("confirmed", "cancelled", "scott"),
    ],
)
def test_transition_by_wrong_actor_is_forbidden(world, origin, to, actor):
    mission = in_state(world, origin)
    who = {"owner": world.owner, "scott": world.scott, "admin": world.admin_m.user}[actor]
    with pytest.raises(Forbidden):
        missions.transition(who, mission.pk, to, reason="Motif", version=mission.version)


def test_admin_can_cancel_and_requester_can_unblock(world):
    blocked = in_state(world, "blocked")
    assert missions.transition(world.owner, blocked.pk, "in_progress", version=blocked.version).state == "in_progress"
    other = in_state(world, "confirmed")
    assert missions.transition(world.admin_m.user, other.pk, "cancelled", version=other.version).state == "cancelled"


@pytest.mark.parametrize(
    "origin,to", [("in_progress", "blocked"), ("in_review", "in_progress"), ("done", "in_progress")]
)
def test_reason_is_mandatory(world, origin, to):
    mission = in_state(world, origin)
    actor = world.scott if origin == "in_progress" else world.owner
    with pytest.raises(ValidationFailed):
        missions.transition(actor, mission.pk, to, reason="  ", version=mission.version)


def test_sending_requires_brief_and_target(world):
    mission = make_mission(world, target=None, send=False, brief="")
    with pytest.raises(ValidationFailed) as exc:
        missions.transition(world.owner, mission.pk, "awaiting_response", version=mission.version)
    assert set(exc.value.fields) == {"brief", "target"}


def test_stale_version_is_refused(world):
    mission = in_state(world, "confirmed")
    with pytest.raises(VersionConflict) as exc:
        missions.transition(world.scott, mission.pk, "in_progress", version=mission.version - 1)
    assert exc.value.fields["current_version"] == mission.version


def test_lead_is_set_on_confirmation_and_notifications_follow(world):
    mission = in_state(world, "confirmed")
    assert mission.lead_membership_id == world.scott_m.pk
    blocked = advance(world, make_mission(world), "blocked")
    assert Notification.objects.filter(user=world.owner, kind="mission.blocked", object_id=blocked.pk).count() == 1
    review = advance(world, make_mission(world), "in_review")
    assert Notification.objects.filter(user=world.owner, kind="mission.to_validate", object_id=review.pk).count() == 1


def test_validator_validates_and_is_notified(world):
    mission = make_mission(world, validator_id=world.admin_m.user.pk)
    mission = advance(world, mission, "in_review")
    assert Notification.objects.filter(user=world.admin_m.user, kind="mission.to_validate").count() == 1
    assert missions.transition(world.admin_m.user, mission.pk, "done", version=mission.version).state == "done"


def test_cancel_informs_assignees_and_cancels_reminders(world):
    from apps.agenda import services as agenda
    from apps.agenda.models import Reminder

    from .conftest import future

    mission = in_state(world, "confirmed")
    reminder = agenda.create_reminder(world.scott, {"mission_id": mission.pk, "remind_at": future(2)})
    missions.transition(world.owner, mission.pk, "cancelled", version=mission.version)
    assert Reminder.objects.get(pk=reminder.pk).status == "cancelled"
    assert Notification.objects.filter(user=world.scott, kind="mission.cancelled").count() == 1
    with pytest.raises(InvalidTransition):
        missions.respond(world.scott, lead_assignment(mission).pk, "declined", "trop tard")


def test_overdue_is_computed_not_a_state(world):
    from datetime import timedelta

    from django.utils import timezone

    mission = in_state(world, "in_progress")
    Mission.objects.filter(pk=mission.pk).update(due_at=timezone.now() - timedelta(hours=1))
    mission.refresh_from_db()
    assert mission.state == "in_progress" and missions.is_overdue(mission)
    done = missions.transition(world.scott, mission.pk, "in_review", version=mission.version)
    done = missions.transition(world.owner, mission.pk, "done", version=done.version)
    assert not missions.is_overdue(done)
