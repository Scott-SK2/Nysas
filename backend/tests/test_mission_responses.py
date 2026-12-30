"""Cahier 6.2, 6.3 : réponses à une affectation et changement important."""

from datetime import time, timedelta

import pytest

from apps.agenda import services as agenda
from apps.missions import services as missions
from apps.missions.models import Comment, Mission, MissionAssignment
from apps.notifications.models import Notification
from common.errors import AlreadyTaken, Forbidden, InvalidTransition, NotFound, ValidationFailed

from .conftest import at
from .helpers import advance, lead_assignment, make_event, make_mission

pytestmark = pytest.mark.django_db


def test_accept_sets_lead_and_repeat_is_a_noop(world):
    mission = make_mission(world)
    a = lead_assignment(mission)
    assert a.response == "pending"
    missions.respond(world.scott, a.pk, "accepted")
    mission.refresh_from_db()
    assert (mission.state, mission.lead_membership_id) == ("confirmed", world.scott_m.pk)
    version = mission.version
    again = missions.respond(world.scott, a.pk, "accepted")  # double appui
    assert again.response == "accepted"
    assert Mission.objects.get(pk=mission.pk).version == version
    assert Notification.objects.filter(user=world.owner, kind="assignment.accepted").count() == 1


def test_decline_keeps_mission_waiting_without_reassignment(world):
    mission = make_mission(world)
    a = lead_assignment(mission)
    missions.respond(world.scott, a.pk, "declined", "Indisponible")
    mission.refresh_from_db()
    assert mission.state == "awaiting_response" and mission.lead_membership_id is None
    assert mission.assignments.filter(removed_at__isnull=True).count() == 1  # aucune réaffectation automatique
    assert Notification.objects.filter(user=world.owner, kind="assignment.declined").count() == 1
    with pytest.raises(InvalidTransition):
        missions.respond(world.scott, a.pk, "accepted")
    # Le demandeur choisit la suite : une nouvelle cible remplace l'affectation refusée.
    missions.add_assignment(world.owner, mission.pk, membership_id=world.member_m.pk, is_lead_target=True)
    assert lead_assignment(mission).membership_id == world.member_m.pk


def test_clarification_creates_comment_then_answer_then_accept(world):
    mission = make_mission(world)
    a = lead_assignment(mission)
    with pytest.raises(ValidationFailed):
        missions.respond(world.scott, a.pk, "clarification", "")
    missions.respond(world.scott, a.pk, "clarification", "Quelle salle ?")
    assert Comment.objects.get(mission=mission).kind == "clarification"
    assert Notification.objects.filter(user=world.owner, kind="assignment.clarification").count() == 1
    assert Mission.objects.get(pk=mission.pk).state == "awaiting_response"
    missions.add_comment(world.owner, mission.pk, "Salle Horta.", "answer")
    assert Notification.objects.filter(user=world.scott, kind="mission.answer").count() == 1
    missions.respond(world.scott, a.pk, "accepted")
    assert Mission.objects.get(pk=mission.pk).state == "confirmed"


def test_nobody_answers_for_someone_else(world):
    mission = make_mission(world, target="member")
    a = lead_assignment(mission)
    for other in (world.owner, world.admin_m.user, world.lead_m.user):
        with pytest.raises(Forbidden):  # visible, mais répondre pour un autre est interdit, même pour un admin
            missions.respond(other, a.pk, "accepted")
    with pytest.raises(NotFound):  # hors périmètre
        missions.respond(world.member2_m.user, a.pk, "accepted")
    assert MissionAssignment.objects.get(pk=a.pk).response == "pending"


def test_partner_team_only_lead_answers(world):
    mission = make_mission(world)
    a = lead_assignment(mission)
    with pytest.raises(NotFound):  # le cadreur ne voit pas la demande adressée à l'équipe
        missions.respond(world.cadreur_m.user, a.pk, "accepted")
    missions.respond(world.scott, a.pk, "accepted")


def test_internal_team_first_acceptance_wins(world):
    mission = make_mission(world, target="team")
    a = lead_assignment(mission)
    missions.respond(world.member_m.user, a.pk, "accepted")
    with pytest.raises(AlreadyTaken):
        missions.respond(world.member2_m.user, a.pk, "accepted")
    assert Mission.objects.get(pk=mission.pk).lead_membership_id == world.member_m.pk


def test_only_team_lead_declines_for_the_team(world):
    mission = make_mission(world, target="team")
    a = lead_assignment(mission)
    with pytest.raises(Forbidden):
        missions.respond(world.member_m.user, a.pk, "declined", "Pas moi")
    missions.respond(world.lead_m.user, a.pk, "declined", "Équipe complète")
    assert MissionAssignment.objects.get(pk=a.pk).response == "declined"


def test_withdrawal_requires_reason_and_reopens_mission(world):
    mission = advance(world, make_mission(world), "in_progress")
    a = lead_assignment(mission)
    with pytest.raises(ValidationFailed):
        missions.respond(world.scott, a.pk, "declined", "")
    missions.respond(world.scott, a.pk, "declined", "Malade")
    mission.refresh_from_db()
    assert (mission.state, mission.lead_membership_id) == ("awaiting_response", None)
    assert MissionAssignment.objects.get(pk=a.pk).response == "declined"


def test_withdrawal_refused_once_in_review(world):
    mission = advance(world, make_mission(world), "in_review")
    with pytest.raises(InvalidTransition):
        missions.respond(world.scott, lead_assignment(mission).pk, "declined", "Trop tard")


def test_secondary_assignment_does_not_change_state(world):
    mission = advance(world, make_mission(world), "confirmed")
    # 4.3 : Scott, responsable de l'équipe partenaire, y affecte son cadreur, et lui seul.
    secondary = missions.add_assignment(world.scott, mission.pk, membership_id=world.cadreur_m.pk)
    with pytest.raises(ValidationFailed):
        missions.add_assignment(world.scott, mission.pk, membership_id=world.member_m.pk)  # annuaire invisible
    with pytest.raises(Forbidden):
        missions.add_assignment(world.cadreur_m.user, mission.pk, membership_id=world.scott_m.pk)
    missions.respond(world.cadreur_m.user, secondary.pk, "declined", "Non")
    mission.refresh_from_db()
    assert (mission.state, mission.lead_membership_id) == ("confirmed", world.scott_m.pk)


def test_removing_the_lead_reopens_the_mission(world):
    mission = advance(world, make_mission(world), "confirmed")
    missions.remove_assignment(world.owner, lead_assignment(mission).pk)
    mission.refresh_from_db()
    assert (mission.state, mission.lead_membership_id) == ("awaiting_response", None)
    assert Notification.objects.filter(user=world.scott, kind="assignment.removed").count() == 1


# --- 6.3 Changement important --------------------------------------------------------------------------------


def test_moving_the_event_asks_for_reconfirmation(world):
    event = make_event(world, start=at(2030, 5, 20, 12))  # date fixe, loin de tout changement d'heure
    mission = advance(world, make_mission(world, event=event), "confirmed")
    reminder = agenda.create_reminder(world.owner, {"event_id": event.pk, "day_before_time": time(18, 0)})
    assert reminder.remind_at == at(2030, 5, 19, 16)
    old_remind = reminder.remind_at
    before = Mission.objects.get(pk=mission.pk).version
    new_start = event.start_at + timedelta(days=2)
    agenda.update_event(
        world.owner, event.pk, {"start_at": new_start, "end_at": new_start + timedelta(hours=3)}, event.version
    )
    mission.refresh_from_db()
    a = lead_assignment(mission)
    assert (mission.state, mission.lead_membership_id, mission.version) == ("awaiting_response", None, before + 1)
    assert (a.response, a.responded_by_id, a.nudged_at) == ("reconfirm", None, None)
    reminder.refresh_from_db()
    assert reminder.remind_at == old_remind + timedelta(days=2)
    assert Notification.objects.filter(user=world.scott, kind="mission.changed").count() == 1
    missions.respond(world.scott, a.pk, "accepted")
    assert Mission.objects.get(pk=mission.pk).state == "confirmed"


def test_changing_the_title_asks_nothing(world):
    event = make_event(world)
    mission = advance(world, make_mission(world, event=event), "confirmed")
    agenda.update_event(world.owner, event.pk, {"title": "Conférence annuelle"}, event.version)
    m = missions.update_mission(
        world.owner, mission.pk, {"title": "Captation HD", "brief": "Nouveau brief"}, mission.version
    )
    assert m.state == "confirmed" and lead_assignment(m).response == "accepted"
    assert not Notification.objects.filter(kind="mission.changed").exists()


def test_changing_mission_location_is_important(world):
    mission = advance(world, make_mission(world), "in_progress")
    m = missions.update_mission(world.owner, mission.pk, {"location": "Liège"}, mission.version)
    assert m.state == "awaiting_response" and lead_assignment(m).response == "reconfirm"


def test_cancelling_event_keeps_missions_and_asks_requester(world):
    event = make_event(world)
    mission = advance(world, make_mission(world, event=event), "confirmed")
    reminder = agenda.create_reminder(world.owner, {"event_id": event.pk, "offset_minutes": 60})
    agenda.cancel_event(world.admin_m.user, event.pk)
    reminder.refresh_from_db()
    assert reminder.status == "cancelled"
    assert Mission.objects.get(pk=mission.pk).state == "confirmed"
    assert Notification.objects.filter(user=world.owner, kind="mission.event_cancelled").count() == 1
