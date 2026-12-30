"""Missions : cycle de vie, affectations, réponses, délais (cahier, chapitre 6).

Toute écriture verrouille d'abord la ligne de la mission (select_for_update) : deux acceptations ou deux
modifications simultanées s'exécutent l'une après l'autre.
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.notifications import services as notifications
from apps.organizations import access
from apps.organizations.models import Membership, Role, Team, TeamMember
from common.errors import AlreadyTaken, Forbidden, InvalidTransition, NotFound, ValidationFailed, VersionConflict

from .models import CLOSED_STATES, Comment, Mission, MissionAssignment, Project, State, TaskItem

R = MissionAssignment.Response
OPEN_RESPONSES = (R.PENDING, R.CLARIFICATION, R.RECONFIRM)
REVERTIBLE_STATES = (State.CONFIRMED, State.IN_PROGRESS, State.BLOCKED)

# (de, vers) -> (rôles autorisés, motif obligatoire). Les transitions « système » n'y figurent pas :
# demandées par l'API, elles sont refusées comme toute transition inconnue (409 INVALID_TRANSITION).
TRANSITIONS = {
    (State.DRAFT, State.AWAITING_RESPONSE): ({"requester"}, False),
    (State.CONFIRMED, State.IN_PROGRESS): ({"lead"}, False),
    (State.IN_PROGRESS, State.BLOCKED): ({"lead"}, True),
    (State.BLOCKED, State.IN_PROGRESS): ({"lead", "requester"}, False),
    (State.IN_PROGRESS, State.IN_REVIEW): ({"lead"}, False),
    (State.IN_REVIEW, State.DONE): ({"requester", "validator"}, False),
    (State.IN_REVIEW, State.IN_PROGRESS): ({"requester", "validator"}, True),
    (State.DONE, State.IN_PROGRESS): ({"requester"}, True),
    **{
        (state, State.CANCELLED): ({"requester", "admin"}, False)
        for state in State
        if state not in (State.DONE, State.CANCELLED)
    },
}

# --- Visibilité ----------------------------------------------------------------------------------------------


def _active_assignments():
    return MissionAssignment.objects.filter(removed_at__isnull=True)


def visible_missions(actor):
    """Missions que l'acteur peut lire. Tout part des memberships actifs : un membre révoqué ne voit plus rien.

    Un brouillon n'est visible que du demandeur et des administrateurs. Pour une équipe partenaire, seul son
    responsable voit la demande adressée à l'équipe ; les autres membres ne voient que leurs affectations.
    """
    memberships = access.active_memberships(actor)
    my_ids = memberships.values("pk")
    my_orgs = memberships.values("organization_id")
    admin_orgs = memberships.filter(role__in=access.PRIVILEGED_ROLES).values("organization_id")
    my_links = TeamMember.objects.filter(membership__in=my_ids)
    led_teams = my_links.filter(is_lead=True).values("team_id")
    open_teams = my_links.filter(team__is_partner=False).values("team_id")
    assigned = _active_assignments().filter(
        Q(membership__in=my_ids)
        | Q(team__in=led_teams)
        | Q(team__in=open_teams)
        | Q(membership__team_links__team__in=led_teams)
    )
    return Mission.objects.filter(
        Q(organization_id__in=admin_orgs)
        | Q(requester=actor, organization_id__in=my_orgs)
        | (
            ~Q(state=State.DRAFT)
            & (
                Q(validator=actor, organization_id__in=my_orgs)
                | Q(lead_membership__in=my_ids)
                | Q(pk__in=assigned.values("mission_id"))
            )
        )
    )


def get_mission(actor, mission_id, *, for_update=False):
    if not visible_missions(actor).filter(pk=mission_id).exists():
        raise NotFound()
    qs = Mission.objects.select_related("organization", "event", "lead_membership__user", "requester", "validator")
    if for_update:
        qs = Mission.objects.select_for_update()
    return qs.get(pk=mission_id)


def list_missions(actor, filters: dict):
    qs = visible_missions(actor)
    if filters.get("organization"):
        access.membership_for(actor, filters["organization"])
        qs = qs.filter(organization_id=filters["organization"])
    if filters.get("state"):
        qs = qs.filter(state=filters["state"])
    if filters.get("priority"):
        qs = qs.filter(priority=filters["priority"])
    if filters.get("project"):
        qs = qs.filter(project_id=filters["project"])
    if filters.get("assignee"):
        qs = qs.filter(
            Q(lead_membership_id=filters["assignee"])
            | Q(pk__in=_active_assignments().filter(membership_id=filters["assignee"]).values("mission_id"))
        )
    if filters.get("overdue"):
        qs = qs.filter(due_at__lt=timezone.now()).exclude(state__in=CLOSED_STATES)
    if filters.get("from"):
        qs = qs.filter(due_at__gte=filters["from"])
    if filters.get("to"):
        qs = qs.filter(due_at__lt=filters["to"])
    return qs.select_related("event", "lead_membership__user", "requester", "validator").prefetch_related(
        "assignments__membership__user", "assignments__team"
    )


def is_overdue(mission, now=None) -> bool:
    """« En retard » n'est pas un état : valeur calculée."""
    return bool(mission.due_at and mission.due_at < (now or timezone.now()) and mission.state not in CLOSED_STATES)


def visible_assignments(actor, mission):
    """Affectations de la mission lisibles par l'acteur. Un prestataire externe ne voit que ce qui touche
    lui-même et ses coéquipiers, jamais les autres intervenants du client."""
    qs = _active_assignments().filter(mission=mission).select_related("membership__user", "team", "responded_by__user")
    mine = access.active_memberships(actor).filter(organization_id=mission.organization_id).first()
    if mine is not None and mine.role == Role.EXTERNAL:
        teams = list(access.team_ids(mine))
        qs = qs.filter(Q(membership=mine) | Q(team_id__in=teams) | Q(membership__team_links__team_id__in=teams))
    return qs.distinct()


def team_has_open_assignments(team_id) -> bool:
    return _active_assignments().filter(team_id=team_id).exclude(mission__state__in=CLOSED_STATES).exists()


# --- Rôles de l'acteur sur une mission -----------------------------------------------------------------------


def _roles(actor, mission) -> set[str]:
    roles = set()
    membership = access.active_memberships(actor).filter(organization_id=mission.organization_id).first()
    if membership is None:
        return roles
    if mission.requester_id == actor.pk:
        roles.add("requester")
    if mission.validator_id == actor.pk:
        roles.add("validator")
    if mission.lead_membership_id == membership.pk:
        roles.add("lead")
    if access.is_admin(membership):
        roles.add("admin")
    return roles


def _recipients(assignment) -> list[User]:
    """Destinataires d'une affectation : la personne, ou les membres de l'équipe cible. Pour une équipe
    partenaire, seulement son responsable."""
    if assignment.membership_id:
        return [assignment.membership.user] if assignment.membership.status == Membership.Status.ACTIVE else []
    links = TeamMember.objects.filter(
        team_id=assignment.team_id, membership__status=Membership.Status.ACTIVE
    ).select_related("membership__user")
    if assignment.team.is_partner:
        links = links.filter(is_lead=True)
    return [link.membership.user for link in links]


def _eligible_responder(actor, assignment):
    """Membership au titre duquel l'acteur peut répondre, ou None. Personne ne répond à la place d'un autre."""
    mine = access.active_memberships(actor).filter(organization_id=assignment.mission.organization_id).first()
    if mine is None:
        return None
    if assignment.membership_id:
        return mine if assignment.membership_id == mine.pk else None
    link = TeamMember.objects.filter(team_id=assignment.team_id, membership=mine).first()
    if link is None or (assignment.team.is_partner and not link.is_lead):
        return None
    return mine


# --- Délais (6.4) --------------------------------------------------------------------------------------------


def compute_response_due(mission, now):
    """Échéance explicite si elle est à venir, sinon 72 h après l'envoi, sans dépasser le début de l'événement."""
    if mission.response_due_at and mission.response_due_at > now:
        due = mission.response_due_at
    else:
        due = now + timedelta(hours=settings.NYSAS["DEFAULT_RESPONSE_DELAY_HOURS"])
    if mission.event_id and now < mission.event.start_at < due:
        due = mission.event.start_at
    return due


def nudge_time(sent_at, due_at):
    """Délai de 48 h ou plus : relance 24 h après l'envoi. Sinon : à la moitié du délai."""
    delay = due_at - sent_at
    return sent_at + timedelta(hours=24) if delay >= timedelta(hours=48) else sent_at + delay / 2


def _send_assignment(assignment, mission, now, *, kind="assignment.created"):
    assignment.sent_at = now
    assignment.due_at = compute_response_due(mission, now)
    assignment.nudged_at = None
    assignment.save()
    notifications.notify_many(
        _recipients(assignment),
        kind,
        obj=mission,
        dedup_key=f"assignment:{assignment.pk}:{kind}:v{mission.version}",
        payload={"assignment_id": str(assignment.pk)},
    )


def _log(actor, action, mission, via="ui", **changes):
    audit.record(actor, action, mission, via=via, changes=changes)


# --- Création et modification --------------------------------------------------------------------------------


def _check_validator(organization_id, validator_id):
    if validator_id is None:
        return None
    ok = Membership.objects.filter(
        organization_id=organization_id, user_id=validator_id, status=Membership.Status.ACTIVE
    ).exclude(role=Role.EXTERNAL)
    if not ok.exists():
        raise ValidationFailed(fields={"validator_id": ["Le valideur doit être un membre interne actif."]})
    return validator_id


def _check_links(actor, organization_id, data):
    from apps.agenda.services import get_event

    if (
        data.get("project_id")
        and not Project.objects.filter(pk=data["project_id"], organization_id=organization_id).exists()
    ):
        raise ValidationFailed(fields={"project_id": ["Projet inconnu dans cette organisation."]})
    if data.get("event_id"):
        try:
            event = get_event(actor, data["event_id"])
        except NotFound:
            event = None
        if event is None or event.organization_id != organization_id:
            raise ValidationFailed(fields={"event_id": ["Événement inconnu dans cette organisation."]})


@transaction.atomic
def create_mission(actor, organization_id, data: dict, *, via="ui"):
    """Crée un brouillon. Avec `target`, ajoute l'affectation cible ; avec `send`, envoie la demande."""
    access.require_capability(actor, organization_id, "mission.create")
    _check_links(actor, organization_id, data)
    mission = Mission.objects.create(
        organization_id=organization_id,
        project_id=data.get("project_id"),
        event_id=data.get("event_id"),
        title=data["title"],
        brief=data.get("brief", ""),
        location=data.get("location", ""),
        requester=actor,
        validator_id=_check_validator(organization_id, data.get("validator_id")),
        due_at=data.get("due_at"),
        response_due_at=data.get("response_due_at"),
        priority=data.get("priority", Mission.Priority.NORMAL),
        deliverables=data.get("deliverables", ""),
    )
    _log(actor, "mission.create", mission, via)
    target = data.get("target")
    if target:
        add_assignment(
            actor,
            mission.pk,
            membership_id=target.get("membership_id"),
            team_id=target.get("team_id"),
            is_lead_target=True,
            via=via,
        )
    if data.get("send"):
        mission = transition(actor, mission.pk, State.AWAITING_RESPONSE, version=mission.version, via=via)
    return get_mission(actor, mission.pk)


@transaction.atomic
def update_mission(actor, mission_id, data: dict, version: int, *, via="ui"):
    """Modifie le contenu (jamais l'état). Changer le lieu ou l'événement lié est un changement important."""
    mission = get_mission(actor, mission_id, for_update=True)
    if not _roles(actor, mission) & {"requester", "admin"}:
        raise Forbidden()
    access.ensure_writable(mission.organization)
    if mission.version != version:
        raise VersionConflict(fields={"current_version": mission.version, "current_state": mission.state})
    if mission.state in CLOSED_STATES:
        raise ValidationFailed("Mission terminée ou annulée : rouvrez-la avant de la modifier.")
    _check_links(actor, mission.organization_id, data)
    if "validator_id" in data:
        _check_validator(mission.organization_id, data["validator_id"])
    changes = {}
    for field in (
        "title",
        "brief",
        "location",
        "deliverables",
        "priority",
        "due_at",
        "response_due_at",
        "validator_id",
        "project_id",
        "event_id",
    ):
        if field in data and getattr(mission, field) != data[field]:
            changes[field] = [str(getattr(mission, field)), str(data[field])]
            setattr(mission, field, data[field])
    if not changes:
        return mission
    mission.version += 1
    important = ("location" in changes or "event_id" in changes) and mission.state != State.DRAFT
    if important:
        _apply_important_change(mission)
    mission.save()
    _log(actor, "mission.update", mission, via, **changes, important=important)
    return mission


def _apply_important_change(mission):
    """Effets du changement important (6.3), dans la transaction appelante. `mission.version` est déjà à jour ;
    l'appelant enregistre la mission."""
    now = timezone.now()
    if mission.state in REVERTIBLE_STATES:
        mission.state = State.AWAITING_RESPONSE
        mission.lead_membership = None
    for assignment in _active_assignments().filter(mission=mission).select_related("membership__user", "team"):
        if assignment.response == R.DECLINED:
            continue
        if assignment.response == R.ACCEPTED:
            assignment.response, assignment.responded_by, assignment.responded_at = R.RECONFIRM, None, None
        elif assignment.response == R.EXPIRED:
            assignment.response = R.PENDING
        # Le délai de réponse repart à zéro.
        _send_assignment(assignment, mission, now, kind="mission.changed")


# --- Affectations --------------------------------------------------------------------------------------------


def _check_can_assign(actor, mission, *, membership=None, team=None, is_lead_target=False):
    mine = access.membership_for(actor, mission.organization_id)
    roles = _roles(actor, mission)
    if "admin" in roles:
        return
    if mine.role == Role.TEAM_LEAD and access.has_capability(mine, "mission.assign"):
        led = set(access.team_ids(mine, lead_only=True))
        in_scope = (team is not None and team.pk in led) or (
            membership is not None and TeamMember.objects.filter(membership=membership, team_id__in=led).exists()
        )
        if in_scope and (not is_lead_target or "requester" in roles):
            return
    if mine.role == Role.EXTERNAL and membership is not None and not is_lead_target:
        # 4.3 : le responsable d'une équipe partenaire visée par la mission y affecte ses coéquipiers, eux seuls.
        targeted = _active_assignments().filter(mission=mission, team__is_partner=True).values("team_id")
        led_here = TeamMember.objects.filter(membership=mine, is_lead=True, team_id__in=targeted).values("team_id")
        if TeamMember.objects.filter(membership=membership, team_id__in=led_here).exists():
            return
    raise Forbidden()


@transaction.atomic
def add_assignment(actor, mission_id, *, membership_id=None, team_id=None, is_lead_target=False, via="ui"):
    mission = get_mission(actor, mission_id, for_update=True)
    access.ensure_writable(mission.organization)
    if bool(membership_id) == bool(team_id):
        raise ValidationFailed("Précisez membership_id ou team_id, un seul des deux.")
    membership = team = None
    if membership_id:
        membership = Membership.objects.filter(
            pk=membership_id, organization_id=mission.organization_id, status=Membership.Status.ACTIVE
        ).first()
    else:
        team = Team.objects.filter(pk=team_id, organization_id=mission.organization_id).first()
    # Même message pour une cible inexistante et pour une cible que l'acteur ne peut pas voir.
    mine = access.membership_for(actor, mission.organization_id)
    unknown = ValidationFailed(fields={"target": ["Personne ou équipe inconnue dans cette organisation."]})
    if membership is None and team is None:
        raise unknown
    if membership and not access.visible_memberships(mine).filter(pk=membership.pk).exists():
        raise unknown
    if team and mine.role == Role.EXTERNAL and team.pk not in set(access.team_ids(mine)):
        raise unknown
    _check_can_assign(actor, mission, membership=membership, team=team, is_lead_target=is_lead_target)
    if mission.state in CLOSED_STATES:
        raise ValidationFailed("Mission terminée ou annulée.")
    if team and not TeamMember.objects.filter(team=team, membership__status=Membership.Status.ACTIVE).exists():
        raise ValidationFailed(fields={"target": ["Cette équipe n'a aucun membre actif."]})
    active = _active_assignments().filter(mission=mission)
    if active.filter(membership=membership, team=team).exclude(response__in=(R.DECLINED, R.EXPIRED)).exists():
        raise ValidationFailed(fields={"target": ["Déjà affecté à cette mission."]})
    now = timezone.now()
    if is_lead_target:
        if mission.state not in (State.DRAFT, State.AWAITING_RESPONSE):
            raise ValidationFailed("La mission a déjà un responsable.")
        current = active.filter(is_lead_target=True).first()
        if current is not None:
            if current.response not in (R.DECLINED, R.EXPIRED):
                raise ValidationFailed("Une affectation cible est déjà en cours : retirez-la d'abord.")
            current.removed_at = now
            current.save(update_fields=["removed_at", "updated_at"])
    assignment = MissionAssignment.objects.create(
        mission=mission, membership=membership, team=team, is_lead_target=is_lead_target
    )
    _log(
        actor,
        "mission.assign",
        mission,
        via,
        assignment_id=str(assignment.pk),
        membership_id=str(membership.pk) if membership else None,
        team_id=str(team.pk) if team else None,
        is_lead_target=is_lead_target,
    )
    if mission.state != State.DRAFT:
        _send_assignment(assignment, mission, now)
    return assignment


def _get_assignment(actor, assignment_id):
    """404 si la mission est hors périmètre ; verrouille la mission puis l'affectation."""
    row = _active_assignments().filter(pk=assignment_id).values("mission_id").first()
    if row is None:
        raise NotFound()
    mission = get_mission(actor, row["mission_id"], for_update=True)
    assignment = (
        MissionAssignment.objects.select_for_update(of=("self",))
        .select_related("membership__user", "team")
        .filter(pk=assignment_id, removed_at__isnull=True)
        .first()
    )
    if assignment is None or not visible_assignments(actor, mission).filter(pk=assignment_id).exists():
        raise NotFound()
    assignment.mission = mission
    return mission, assignment


def _revert_to_awaiting(mission):
    mission.state = State.AWAITING_RESPONSE
    mission.lead_membership = None
    mission.version += 1
    mission.save()


@transaction.atomic
def remove_assignment(actor, assignment_id, *, via="ui"):
    mission, assignment = _get_assignment(actor, assignment_id)
    _check_can_assign(
        actor, mission, membership=assignment.membership, team=assignment.team, is_lead_target=assignment.is_lead_target
    )
    if mission.state in CLOSED_STATES:
        raise ValidationFailed("Mission terminée ou annulée.")
    recipients = _recipients(assignment)
    if assignment.is_lead_target and assignment.response == R.ACCEPTED:
        if mission.state not in REVERTIBLE_STATES:
            raise InvalidTransition("Le responsable ne peut pas être retiré dans cet état.")
        recipients = [mission.lead_membership.user]
        _revert_to_awaiting(mission)
    assignment.removed_at = timezone.now()
    assignment.save(update_fields=["removed_at", "updated_at"])
    _log(actor, "mission.unassign", mission, via, assignment_id=str(assignment.pk))
    notifications.notify_many(
        recipients, "assignment.removed", obj=mission, dedup_key=f"assignment:{assignment.pk}:removed"
    )


# --- Réponses (6.2) ------------------------------------------------------------------------------------------


@transaction.atomic
def respond(actor, assignment_id, response: str, message: str = "", *, via="ui"):
    mission, assignment = _get_assignment(actor, assignment_id)
    responder = _eligible_responder(actor, assignment)
    if responder is None:
        raise Forbidden("Seule la personne affectée peut répondre.")
    access.ensure_writable(mission.organization)
    message = (message or "").strip()
    current = assignment.response
    same_person = assignment.responded_by_id == responder.pk

    if current == response and same_person and response != R.CLARIFICATION:
        return assignment  # répéter la même réponse : 200 sans effet
    if current == R.ACCEPTED and not same_person:
        raise AlreadyTaken()  # équipe cible : un autre membre a déjà accepté
    if mission.state in (State.DRAFT, State.CANCELLED, State.DONE):
        raise InvalidTransition("Cette mission n'attend plus de réponse.")
    if current == R.DECLINED:
        raise InvalidTransition("Un refus est définitif : le demandeur peut vous solliciter à nouveau.")

    now = timezone.now()
    if response == R.ACCEPTED:
        if assignment.is_lead_target:
            if mission.state != State.AWAITING_RESPONSE:
                raise InvalidTransition("Cette mission n'attend plus de réponse.")
            mission.lead_membership = responder
            mission.state = State.CONFIRMED
            mission.version += 1
            mission.save()
    elif response == R.DECLINED:
        if current == R.ACCEPTED:
            # Désistement : motif obligatoire ; si c'est le responsable, la mission attend à nouveau une réponse.
            if not message:
                raise ValidationFailed(fields={"message": ["Un désistement exige un motif."]})
            if assignment.is_lead_target:
                if mission.state not in REVERTIBLE_STATES:
                    raise InvalidTransition("Le désistement n'est plus possible dans cet état.")
                _revert_to_awaiting(mission)
        elif assignment.team_id and not _may_answer_for_team(responder, assignment):
            raise Forbidden("Seul le responsable de l'équipe peut refuser au nom de l'équipe.")
    elif response == R.CLARIFICATION:
        if current == R.ACCEPTED:
            raise InvalidTransition("Demande déjà acceptée : utilisez les commentaires.")
        if not message:
            raise ValidationFailed(fields={"message": ["Précisez votre question."]})
        if assignment.team_id and not _may_answer_for_team(responder, assignment):
            raise Forbidden("Seul le responsable de l'équipe peut demander des précisions au nom de l'équipe.")
        Comment.objects.create(mission=mission, author=actor, body=message, kind=Comment.Kind.CLARIFICATION)
    else:
        raise ValidationFailed(fields={"response": ["Réponse inconnue."]})

    assignment.response = response
    assignment.response_reason = message if response == R.DECLINED else ""
    assignment.responded_by = responder
    assignment.responded_at = now
    assignment.save()
    _log(
        actor, "mission.respond", mission, via, assignment_id=str(assignment.pk), response=response, state=mission.state
    )
    if mission.requester_id != actor.pk:
        notifications.notify(
            mission.requester,
            f"assignment.{response}",
            obj=mission,
            dedup_key=f"assignment:{assignment.pk}:{response}:{int(now.timestamp() * 1000)}",
            payload={"assignment_id": str(assignment.pk)},
        )
    return assignment


@transaction.atomic
def send_nudge(actor, assignment_id, *, via="ui"):
    """Relance manuelle par le demandeur ou un administrateur. Elle ne remplace pas la relance automatique."""
    mission, assignment = _get_assignment(actor, assignment_id)
    if not _roles(actor, mission) & {"requester", "admin"}:
        raise Forbidden()
    if assignment.response not in OPEN_RESPONSES or mission.state in (State.DRAFT, *CLOSED_STATES):
        raise ValidationFailed("Cette affectation n'attend pas de réponse.")
    now = timezone.now()
    notifications.notify_many(
        _recipients(assignment),
        "assignment.nudge",
        obj=mission,
        dedup_key=f"assignment:{assignment.pk}:manual_nudge:{int(now.timestamp() // 3600)}",
        payload={"assignment_id": str(assignment.pk)},
    )
    _log(actor, "mission.nudge", mission, via, assignment_id=str(assignment.pk))
    return assignment


def _may_answer_for_team(responder, assignment) -> bool:
    """Refuser ou demander des précisions engage toute l'équipe : réservé à son responsable, s'il y en a un."""
    links = TeamMember.objects.filter(team_id=assignment.team_id, membership__status=Membership.Status.ACTIVE)
    leads = set(links.filter(is_lead=True).values_list("membership_id", flat=True))
    return not leads or responder.pk in leads


def pending_assignments(actor):
    """Demandes qui attendent une réponse de l'acteur (écran « Demandes »)."""
    my_ids = access.active_memberships(actor).values("pk")
    links = TeamMember.objects.filter(membership__in=my_ids)
    answerable_teams = links.filter(Q(team__is_partner=False) | Q(is_lead=True)).values("team_id")
    return (
        _active_assignments()
        .filter(Q(membership__in=my_ids) | Q(team__in=answerable_teams))
        .filter(response__in=OPEN_RESPONSES, sent_at__isnull=False)
        .exclude(mission__state__in=(State.DRAFT, *CLOSED_STATES))
        .select_related("mission__event", "mission__requester", "team", "membership__user")
    )


# --- Transitions (6.1) ---------------------------------------------------------------------------------------


@transaction.atomic
def transition(actor, mission_id, to: str, *, reason: str = "", version: int, via="ui"):
    mission = get_mission(actor, mission_id, for_update=True)
    rule = TRANSITIONS.get((mission.state, to))
    if mission.version != version:
        raise VersionConflict(fields={"current_version": mission.version, "current_state": mission.state})
    if rule is None:
        raise InvalidTransition(f"Transition refusée : {mission.state} vers {to}.")
    allowed_roles, reason_required = rule
    if not _roles(actor, mission) & allowed_roles:
        raise Forbidden()
    access.ensure_writable(mission.organization)
    reason = (reason or "").strip()
    if reason_required and not reason:
        raise ValidationFailed(fields={"reason": ["Motif obligatoire."]})

    origin, now = mission.state, timezone.now()
    lead = mission.lead_membership.user if mission.lead_membership_id else None
    validator = mission.validator or mission.requester
    mission.state = to
    mission.version += 1
    key = f"mission:{mission.pk}:{to}:v{mission.version}"

    if to == State.AWAITING_RESPONSE:
        assignments = list(_active_assignments().filter(mission=mission).select_related("membership__user", "team"))
        missing = {}
        if not mission.brief.strip():
            missing["brief"] = ["Le brief est obligatoire pour envoyer la demande."]
        if not any(a.is_lead_target for a in assignments):
            missing["target"] = ["Désignez la personne ou l'équipe à qui la demande s'adresse."]
        if missing:
            raise ValidationFailed(fields=missing)
        mission.save()
        for assignment in assignments:
            _send_assignment(assignment, mission, now)
    else:
        mission.save()

    if to == State.CANCELLED:
        from apps.agenda.services import cancel_reminders_for_mission

        cancel_reminders_for_mission(mission.pk)
        recipients = [lead]
        for assignment in _active_assignments().filter(mission=mission).exclude(response=R.DECLINED):
            if assignment.sent_at:
                recipients += _recipients(assignment)
        notifications.notify_many(
            [u for u in recipients if u and u.pk != actor.pk], "mission.cancelled", obj=mission, dedup_key=key
        )
    elif to == State.BLOCKED:
        notifications.notify_many([mission.requester], "mission.blocked", obj=mission, dedup_key=key)
    elif to == State.IN_REVIEW:
        notifications.notify_many([validator], "mission.to_validate", obj=mission, dedup_key=key)
    elif to == State.DONE:
        notifications.notify_many([lead], "mission.done", obj=mission, dedup_key=key)
    elif to == State.IN_PROGRESS and origin in (State.IN_REVIEW, State.DONE):
        notifications.notify_many([lead], "mission.corrections", obj=mission, dedup_key=key)
    elif to == State.IN_PROGRESS and origin == State.BLOCKED:
        others = [u for u in (lead, mission.requester) if u and u.pk != actor.pk]
        notifications.notify_many(others, "mission.unblocked", obj=mission, dedup_key=key)

    _log(actor, "mission.transition", mission, via, state=[origin, to], reason=reason)
    return mission


# --- Commentaires, sous-tâches, historique -------------------------------------------------------------------


def list_comments(actor, mission_id):
    mission = get_mission(actor, mission_id)
    return Comment.objects.filter(mission=mission).select_related("author")


@transaction.atomic
def add_comment(actor, mission_id, body: str, kind=Comment.Kind.COMMENT, *, via="ui"):
    mission = get_mission(actor, mission_id, for_update=True)
    access.ensure_writable(mission.organization)
    if kind == Comment.Kind.CLARIFICATION:
        raise ValidationFailed(fields={"kind": ["Une demande de précisions passe par la réponse à l'affectation."]})
    if kind == Comment.Kind.ANSWER and not _roles(actor, mission) & {"requester", "validator", "admin"}:
        raise Forbidden()
    comment = Comment.objects.create(mission=mission, author=actor, body=body, kind=kind)
    _log(actor, "mission.comment", mission, via, comment_id=str(comment.pk), kind=kind)
    if kind == Comment.Kind.ANSWER:
        askers = User.objects.filter(
            pk__in=Comment.objects.filter(mission=mission, kind=Comment.Kind.CLARIFICATION).values("author_id")
        ).exclude(pk=actor.pk)
        notifications.notify_many(askers, "mission.answer", obj=mission, dedup_key=f"comment:{comment.pk}")
    return comment


def list_tasks(actor, mission_id):
    return TaskItem.objects.filter(mission=get_mission(actor, mission_id))


def _check_assignee(mission, assignee_id):
    if (
        assignee_id
        and not Membership.objects.filter(
            pk=assignee_id, organization_id=mission.organization_id, status=Membership.Status.ACTIVE
        ).exists()
    ):
        raise ValidationFailed(fields={"assignee_id": ["Membre inconnu dans cette organisation."]})


@transaction.atomic
def add_task(actor, mission_id, data: dict, *, via="ui"):
    mission = get_mission(actor, mission_id, for_update=True)
    if not _roles(actor, mission) & {"requester", "lead", "admin"}:
        raise Forbidden()
    access.ensure_writable(mission.organization)
    _check_assignee(mission, data.get("assignee_id"))
    task = TaskItem.objects.create(
        mission=mission,
        title=data["title"],
        assignee_id=data.get("assignee_id"),
        position=data.get("position", mission.tasks.count()),
    )
    _log(actor, "mission.task_add", mission, via, task_id=str(task.pk))
    return task


@transaction.atomic
def update_task(actor, task_id, data: dict, *, via="ui"):
    task = TaskItem.objects.select_related("assignee").filter(pk=task_id).first()
    if task is None:
        raise NotFound()
    mission = get_mission(actor, task.mission_id, for_update=True)
    access.ensure_writable(mission.organization)
    manager = bool(_roles(actor, mission) & {"requester", "lead", "admin"})
    is_assignee = task.assignee is not None and task.assignee.user_id == actor.pk
    if not manager and not (is_assignee and set(data) <= {"done"}):
        raise Forbidden()
    _check_assignee(mission, data.get("assignee_id"))
    for field in ("title", "assignee_id", "done", "position"):
        if field in data:
            setattr(task, field, data[field])
    task.save()
    _log(actor, "mission.task_update", mission, via, task_id=str(task.pk), done=task.done)
    return task


def history(actor, mission_id):
    mission = get_mission(actor, mission_id)
    return audit.history(Mission._meta.db_table, mission.pk)


# --- Projets -------------------------------------------------------------------------------------------------


def list_projects(actor, organization_id):
    mine = access.membership_for(actor, organization_id)
    if mine.role == Role.EXTERNAL:
        raise Forbidden()
    return Project.objects.filter(organization_id=organization_id)


def _check_project_lead(organization_id, data):
    if (
        data.get("lead_membership_id")
        and not Membership.objects.filter(
            pk=data["lead_membership_id"], organization_id=organization_id, status=Membership.Status.ACTIVE
        ).exists()
    ):
        raise ValidationFailed(fields={"lead_membership_id": ["Membre inconnu dans cette organisation."]})


@transaction.atomic
def create_project(actor, organization_id, data: dict):
    mine = access.require_capability(actor, organization_id, "mission.create")
    if not access.is_admin(mine):
        raise Forbidden()
    _check_project_lead(organization_id, data)
    project = Project.objects.create(organization_id=organization_id, **data)
    audit.record(actor, "project.create", project)
    return project


@transaction.atomic
def update_project(actor, project_id, data: dict):
    project = Project.objects.select_for_update().filter(pk=project_id).first()
    if project is None:
        raise NotFound()
    mine = access.membership_for(actor, project.organization_id)
    if mine.role == Role.EXTERNAL:
        raise NotFound()
    if not access.is_admin(mine):
        raise Forbidden()
    access.ensure_writable(mine.organization)
    _check_project_lead(project.organization_id, data)
    for field, value in data.items():
        setattr(project, field, value)
    project.save()
    audit.record(actor, "project.update", project)
    return project


# --- Tâches périodiques --------------------------------------------------------------------------------------


def process_response_deadlines(batch=200) -> dict:
    """Relances et expirations (6.4). Rejouable : nudged_at et l'état de la réponse servent de garde-fou."""
    now = timezone.now()
    nudged = expired = 0
    with transaction.atomic():
        open_assignments = (
            _active_assignments()
            .select_for_update(skip_locked=True, of=("self",))
            .filter(response__in=OPEN_RESPONSES, sent_at__isnull=False, due_at__isnull=False)
            .exclude(mission__state__in=(State.DRAFT, *CLOSED_STATES))
            .select_related("mission__requester", "membership__user", "team")
            .order_by("due_at")[:batch]
        )
        for assignment in open_assignments:
            stamp = int(assignment.sent_at.timestamp())
            if assignment.due_at <= now:
                assignment.response = R.EXPIRED
                assignment.save(update_fields=["response", "updated_at"])
                notifications.notify(
                    assignment.mission.requester,
                    "assignment.expired",
                    obj=assignment.mission,
                    dedup_key=f"assignment:{assignment.pk}:expired:{stamp}",
                    payload={"assignment_id": str(assignment.pk)},
                )
                audit.record(
                    None,
                    "mission.assignment_expired",
                    assignment.mission,
                    changes={"assignment_id": str(assignment.pk)},
                )
                expired += 1
            elif assignment.nudged_at is None and nudge_time(assignment.sent_at, assignment.due_at) <= now:
                assignment.nudged_at = now
                assignment.save(update_fields=["nudged_at", "updated_at"])
                notifications.notify_many(
                    _recipients(assignment),
                    "assignment.nudge",
                    obj=assignment.mission,
                    dedup_key=f"assignment:{assignment.pk}:nudge:{stamp}",
                    payload={"assignment_id": str(assignment.pk)},
                )
                nudged += 1
    return {"nudged": nudged, "expired": expired}


def flag_due_missions() -> int:
    """Échéance dans 24 h : le responsable. Retard : le responsable et le demandeur. Une fois par échéance."""
    now = timezone.now()
    flagged = 0
    with transaction.atomic():
        missions = (
            Mission.objects.filter(due_at__isnull=False, due_at__lte=now + timedelta(hours=24))
            .exclude(state__in=(State.DRAFT, *CLOSED_STATES))
            .select_related("requester", "lead_membership__user")
        )
        for mission in missions:
            lead = mission.lead_membership.user if mission.lead_membership_id else None
            stamp = int(mission.due_at.timestamp())
            if mission.due_at < now:
                notifications.notify_many(
                    [lead, mission.requester],
                    "mission.overdue",
                    obj=mission,
                    dedup_key=f"mission:{mission.pk}:overdue:{stamp}",
                )
            else:
                notifications.notify_many(
                    [lead], "mission.due_soon", obj=mission, dedup_key=f"mission:{mission.pk}:due_soon:{stamp}"
                )
            flagged += 1
    return flagged


# --- Vue du jour ---------------------------------------------------------------------------------------------


def today(actor):
    from zoneinfo import ZoneInfo

    from apps.agenda.models import Event
    from apps.agenda.services import visible_events

    now = timezone.now()
    local = now.astimezone(ZoneInfo(actor.timezone))
    day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    mine = visible_missions(actor).exclude(state__in=(State.DRAFT, *CLOSED_STATES))
    requested = mine.filter(Q(requester=actor) | Q(validator=actor))
    stalled = _active_assignments().filter(is_lead_target=True, response__in=(R.DECLINED, R.EXPIRED))
    return {
        "date": day_start.date(),
        "events": visible_events(actor)
        .filter(status=Event.Status.SCHEDULED, start_at__lt=day_end, end_at__gt=day_start)
        .order_by("start_at"),
        "missions_at_risk": mine.filter(Q(due_at__lte=now + timedelta(hours=24)) | Q(state=State.BLOCKED)).order_by(
            "due_at"
        ),
        "pending_responses": pending_assignments(actor).order_by("due_at"),
        "decisions": requested.filter(
            Q(state=State.IN_REVIEW) | Q(state=State.AWAITING_RESPONSE, pk__in=stalled.values("mission_id"))
        ).order_by("updated_at"),
    }
