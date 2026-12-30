"""Raccourcis de scénario : passent par les services, comme le feraient les vues et l'assistant."""

from datetime import timedelta

from apps.agenda import services as agenda
from apps.missions import services as missions
from apps.missions.models import Mission

from .conftest import future


def make_event(world, start=None, hours=3, **extra):
    start = start or future(30)
    event, _, _ = agenda.create_event(
        world.owner,
        {
            "organization_id": world.org.pk,
            "title": "Conférence",
            "start_at": start,
            "end_at": start + timedelta(hours=hours),
            "timezone": "Europe/Brussels",
            "location": "Bruxelles",
            "visibility": "organization",
            **extra,
        },
    )
    return event


def make_mission(world, *, target="partner", send=True, event=None, **extra):
    """Mission demandée par le dirigeant, adressée à l'équipe partenaire (ou à `target`)."""
    targets = {
        "partner": {"team_id": world.partner.pk},
        "team": {"team_id": world.team.pk},
        "member": {"membership_id": world.member_m.pk},
        None: None,
    }
    data = {"title": "Captation", "brief": "Filmer la conférence.", "send": send, **extra}
    if targets[target]:
        data["target"] = targets[target]
    if event is not None:
        data["event_id"] = event.pk
    return missions.create_mission(world.owner, world.org.pk, data)


def lead_assignment(mission):
    return mission.assignments.get(is_lead_target=True, removed_at__isnull=True)


def advance(world, mission, state):
    """Amène la mission dans l'état voulu par le chemin nominal."""
    path = ["awaiting_response", "confirmed", "in_progress", "blocked", "in_review", "done", "cancelled"]
    assert state in path
    refresh = lambda: Mission.objects.get(pk=mission.pk)  # noqa: E731
    if state == "awaiting_response":
        return refresh()
    missions.respond(world.scott, lead_assignment(mission).pk, "accepted")
    if state == "confirmed":
        return refresh()
    if state == "cancelled":
        return missions.transition(world.owner, mission.pk, "cancelled", version=refresh().version)
    m = missions.transition(world.scott, mission.pk, "in_progress", version=refresh().version)
    if state == "in_progress":
        return m
    if state == "blocked":
        return missions.transition(world.scott, mission.pk, "blocked", reason="Matériel", version=m.version)
    m = missions.transition(world.scott, mission.pk, "in_review", version=m.version)
    if state == "in_review":
        return m
    return missions.transition(world.owner, mission.pk, "done", version=m.version)
