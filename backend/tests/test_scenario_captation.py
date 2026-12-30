"""Scénario de référence (cahier 2.1), sans IA, entièrement par l'API HTTP.

« J'ai une conférence le 20 mai 2027 à 14h à Bruxelles. J'aimerais que Scott et son équipe viennent filmer.
Prévois aussi un rappel la veille. » Couvre aussi US-03 à US-08 et US-18.
"""

import pytest

from apps.audit.models import AuditLog

from .conftest import api, idem

pytestmark = pytest.mark.django_db


def kinds(client):
    return [n["kind"] for n in client.get("/api/v1/notifications").json()["results"]]


def test_captation_end_to_end_without_ai(world):
    owner, scott, cadreur = api(world.owner), api(world.scott), api(world.cadreur_m.user)
    org = str(world.org.pk)

    # 1. Le dirigeant crée l'événement, la mission liée et le rappel de la veille.
    event = owner.post(
        "/api/v1/events",
        {
            "organization_id": org, "title": "Conférence", "location": "Bruxelles", "timezone": "Europe/Brussels",
            "start_at": "2027-05-20T14:00:00+02:00", "end_at": "2027-05-20T17:00:00+02:00",
            "visibility": "organization",
        },
        **idem(),
    ).json()["event"]  # fmt: skip
    mission = owner.post(
        "/api/v1/missions",
        {
            "organization_id": org, "title": "Captation de la conférence",
            "brief": "Filmer la conférence du 20 mai, de 14h à 17h.", "event_id": event["id"],
            "target": {"team_id": str(world.partner.pk)}, "send": True,
        },
        **idem(),
    )  # fmt: skip
    assert mission.status_code == 201
    mission = mission.json()
    assert mission["state"] == "awaiting_response" and mission["lead"] is None
    reminder = owner.post("/api/v1/reminders", {"event_id": event["id"], "day_before_time": "18:00"}, **idem()).json()
    assert reminder["remind_at"] == "2027-05-19T16:00:00Z"  # la veille à 18h, heure de Bruxelles

    # 2. Scott est notifié ; le push ne porterait ni titre, ni client, ni lieu (charge minimale).
    note = scott.get("/api/v1/notifications").json()["results"][0]
    assert note["kind"] == "assignment.created" and note["object_id"] == mission["id"]
    assert set(note["payload"]) == {"assignment_id"}
    assert kinds(cadreur) == []  # équipe partenaire : seul son responsable reçoit la demande

    # 3. US-18 : Scott voit la mission et l'événement lié, et rien d'autre du client.
    pending = scott.get("/api/v1/assignments").json()["results"]
    assert len(pending) == 1 and pending[0]["mission"]["title"] == "Captation de la conférence"
    assignment_id = pending[0]["id"]
    detail = scott.get(f"/api/v1/missions/{mission['id']}").json()
    assert detail["event"]["location"] == "Bruxelles" and detail["event"]["start_at"] == "2027-05-20T12:00:00Z"
    assert scott.get(f"/api/v1/events/{event['id']}").status_code == 200
    assert cadreur.get(f"/api/v1/missions/{mission['id']}").status_code == 404
    assert scott.get(f"/api/v1/organizations/{org}/contacts").status_code == 403
    assert scott.get(f"/api/v1/organizations/{org}/projects").status_code == 403

    # 4. US-05 : Scott demande des précisions, le dirigeant répond dans la mission.
    answer_url = f"/api/v1/assignments/{assignment_id}/responses"
    asked = scott.post(answer_url, {"response": "clarification", "message": "Combien de caméras ?"}, **idem())
    assert asked.json()["response"] == "clarification"
    # US-08 : à l'écran, « demande des précisions » se distingue de l'absence de réponse et du refus.
    assert owner.get(f"/api/v1/missions/{mission['id']}").json()["assignments"][0]["response"] == "clarification"
    assert "assignment.clarification" in kinds(owner)
    comments_url = f"/api/v1/missions/{mission['id']}/comments"
    assert owner.post(comments_url, {"body": "Deux caméras.", "kind": "answer"}, **idem()).status_code == 201
    assert [c["kind"] for c in scott.get(comments_url).json()["results"]] == ["clarification", "answer"]
    assert "mission.answer" in kinds(scott)

    # 5. US-04 : Scott accepte. Double appui : une seule réponse.
    key = idem()
    assert scott.post(answer_url, {"response": "accepted"}, **key).json()["response"] == "accepted"
    assert scott.post(answer_url, {"response": "accepted"}, **key).status_code == 200
    assert scott.post(answer_url, {"response": "accepted"}, **idem()).status_code == 200
    seen = owner.get(f"/api/v1/missions/{mission['id']}").json()
    assert seen["state"] == "confirmed" and seen["lead"]["full_name"] == "Scott"
    assert kinds(owner).count("assignment.accepted") == 1
    # Répondre pour un autre : refusé, même pour le dirigeant.
    assert owner.post(answer_url, {"response": "declined"}, **idem()).status_code == 403

    # 6. 4.3 : Scott fait intervenir son cadreur, qui ne voit que cette mission.
    added = scott.post(
        f"/api/v1/missions/{mission['id']}/assignments", {"membership_id": str(world.cadreur_m.pk)}, **idem()
    )
    assert added.status_code == 201
    assert [m["id"] for m in cadreur.get("/api/v1/missions").json()["results"]] == [mission["id"]]
    cadreur.post(f"/api/v1/assignments/{added.json()['id']}/responses", {"response": "accepted"}, **idem())

    # 7. US-06 : la conférence est déplacée. Tout le monde reconfirme, le rappel suit.
    moved = owner.patch(
        f"/api/v1/events/{event['id']}",
        {"start_at": "2027-05-21T14:00:00+02:00", "end_at": "2027-05-21T17:00:00+02:00", "version": event["version"]},
    )
    assert moved.status_code == 200
    after = owner.get(f"/api/v1/missions/{mission['id']}").json()
    assert after["state"] == "awaiting_response" and after["lead"] is None
    assert {a["response"] for a in after["assignments"]} == {"reconfirm"}
    assert owner.get("/api/v1/reminders").json()["results"][0]["remind_at"] == "2027-05-20T16:00:00Z"
    assert "mission.changed" in kinds(scott) and "mission.changed" in kinds(cadreur)
    assert scott.post(answer_url, {"response": "accepted"}, **idem()).status_code == 200

    # 8. Réalisation : démarrage, blocage, reprise, soumission, corrections, validation.
    transitions_url = f"/api/v1/missions/{mission['id']}/transitions"

    def move(client, to, reason=None):
        version = owner.get(f"/api/v1/missions/{mission['id']}").json()["version"]
        return client.post(transitions_url, {"to": to, "reason": reason, "version": version})

    assert move(owner, "in_progress").status_code == 403  # seul le responsable démarre
    assert move(scott, "in_progress").json()["state"] == "in_progress"
    assert move(scott, "done").json()["error"]["code"] == "INVALID_TRANSITION"
    assert move(scott, "blocked").status_code == 400  # motif obligatoire
    assert move(scott, "blocked", "Accès à la salle refusé").json()["state"] == "blocked"
    assert "mission.blocked" in kinds(owner)
    at_risk = owner.get("/api/v1/today").json()["missions_at_risk"]
    assert [m["id"] for m in at_risk] == [mission["id"]]
    assert move(owner, "in_progress").json()["state"] == "in_progress"
    assert move(scott, "in_review").json()["state"] == "in_review"
    assert [m["id"] for m in owner.get("/api/v1/today").json()["decisions"]] == [mission["id"]]
    assert move(owner, "in_progress", "Le son est à reprendre").json()["state"] == "in_progress"
    assert move(scott, "in_review").status_code == 200
    stale = scott.post(transitions_url, {"to": "done", "version": 1})
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert move(scott, "done").status_code == 403  # le responsable ne valide pas son propre travail
    assert move(owner, "done").json()["state"] == "done"

    # 9. L'historique est lisible et chaque écriture est auditée.
    history = owner.get(f"/api/v1/missions/{mission['id']}/history").json()["results"]
    actions = [h["action"] for h in history]
    assert actions[0] == "mission.create" and actions.count("mission.transition") == 8
    assert "mission.important_change" in actions and actions.count("mission.respond") == 4
    assert all(h["correlation_id"] for h in history)
    assert AuditLog.objects.filter(organization_id=world.org.pk, action="event.update").count() == 1
    assert scott.get(f"/api/v1/organizations/{org}/audit").status_code == 403


def test_us07_reassign_a_blocked_mission_keeps_history(world):
    from apps.missions import services as missions

    from .helpers import advance, lead_assignment, make_mission

    mission = advance(world, make_mission(world), "blocked")
    owner = api(world.owner)
    # Seules les personnes autorisées peuvent être proposées : un membre d'une autre organisation est refusé.
    refused = owner.post(
        f"/api/v1/missions/{mission.pk}/assignments",
        {"membership_id": str(world.other_org_member_m.pk), "is_lead_target": True},
        **idem(),
    )
    assert refused.status_code == 400
    assert owner.delete(f"/api/v1/assignments/{lead_assignment(mission).pk}").status_code == 204
    added = owner.post(
        f"/api/v1/missions/{mission.pk}/assignments",
        {"membership_id": str(world.member_m.pk), "is_lead_target": True},
        **idem(),
    )
    assert added.status_code == 201
    missions.respond(world.member_m.user, added.json()["id"], "accepted")
    detail = owner.get(f"/api/v1/missions/{mission.pk}").json()
    assert detail["state"] == "confirmed" and detail["lead"]["full_name"] == "Collab"
    # L'ancien responsable n'y a plus accès, mais l'historique le garde.
    assert api(world.scott).get(f"/api/v1/missions/{mission.pk}").status_code == 404
    history = owner.get(f"/api/v1/missions/{mission.pk}/history").json()["results"]
    first_answer = next(h for h in history if h["action"] == "mission.respond")
    assert first_answer["actor_name"] == "Scott" and "mission.unassign" in [h["action"] for h in history]


def test_us08_waiting_missions_distinguish_silence_refusal_and_lateness(world):
    from datetime import timedelta

    from apps.missions import services as missions
    from apps.missions.models import MissionAssignment

    from .helpers import lead_assignment, make_mission

    silent, refused, late = make_mission(world), make_mission(world), make_mission(world)
    missions.respond(world.scott, lead_assignment(refused).pk, "declined", "Indisponible")
    a = lead_assignment(late)
    MissionAssignment.objects.filter(pk=a.pk).update(
        sent_at=a.sent_at - timedelta(hours=80), due_at=a.due_at - timedelta(hours=80)
    )
    missions.process_response_deadlines()
    owner = api(world.owner)
    waiting = owner.get("/api/v1/missions?state=awaiting_response").json()["results"]
    assert len(waiting) == 3
    answers = {
        m.pk: owner.get(f"/api/v1/missions/{m.pk}").json()["assignments"][0]["response"]
        for m in (silent, refused, late)
    }
    assert answers == {silent.pk: "pending", refused.pk: "declined", late.pk: "expired"}
    # Le refus et le délai dépassé demandent une décision du demandeur ; le silence, pas encore.
    decisions = {m["id"] for m in owner.get("/api/v1/today").json()["decisions"]}
    assert decisions == {str(refused.pk), str(late.pk)}
    assert [p["mission"]["id"] for p in api(world.scott).get("/api/v1/today").json()["pending_responses"]] == [
        str(silent.pk)
    ]
