"""Outils de l'assistant (cahier 8.3). Chaque outil appelle un service métier avec les droits de l'utilisateur.

Il n'existe ni outil d'envoi libre, ni outil d'export, de paiement, de changement de rôle ou de suppression :
les notifications découlent des services métier.
"""

from dataclasses import dataclass, field
from datetime import time

from django.conf import settings
from rest_framework import serializers

from apps.agenda import services as agenda
from apps.missions import services as missions
from apps.organizations import access
from apps.organizations.models import Contact, Role, Team
from common.errors import ValidationFailed
from common.time import spell_moment, spell_range, validate_timezone

READ, REVERSIBLE, COLLABORATIVE, IMPACT = "lecture", "reversible", "collaboratif", "impact"
RISK_ORDER = [READ, REVERSIBLE, COLLABORATIVE, IMPACT]
MAX_ROWS = 30


@dataclass
class Context:
    actor: object
    membership: object  # membership actif de l'acteur dans l'organisation de la conversation
    refs: dict = field(default_factory=dict)  # "act1" -> objet créé par une action précédente du groupe
    conflicts: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    via: str = "assistant"

    @property
    def organization_id(self):
        return self.membership.organization_id

    @property
    def tz(self):
        return self.actor.timezone


class Args(serializers.Serializer):
    """Arguments d'un outil. Un argument inconnu est refusé : le modèle ne peut pas inventer de champ."""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({name: ["Argument inconnu."] for name in sorted(unknown)})
        return super().to_internal_value(data)


def args_class(name, **fields):
    return type(name, (Args,), fields)


def opt(field_class, **kwargs):
    return field_class(required=False, allow_null=True, **kwargs)


class Target(Args):
    membership_id = opt(serializers.UUIDField)
    team_id = opt(serializers.UUIDField)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if bool(attrs.get("membership_id")) == bool(attrs.get("team_id")):
            raise serializers.ValidationError("Précisez membership_id ou team_id, un seul des deux.")
        return attrs


class Participant(Args):
    membership_id = opt(serializers.UUIDField)
    contact_id = opt(serializers.UUIDField)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if bool(attrs.get("membership_id")) == bool(attrs.get("contact_id")):
            raise serializers.ValidationError("Précisez membership_id ou contact_id, un seul des deux.")
        return attrs


# --- Outils de lecture ---------------------------------------------------------------------------------------


def _event_row(event):
    return {
        "id": str(event.pk), "title": event.title, "start_at": event.start_at.isoformat(),
        "end_at": event.end_at.isoformat(), "timezone": event.timezone, "location": event.location,
        "status": event.status, "version": event.version,
    }  # fmt: skip


def _mission_row(mission):
    return {
        "id": str(mission.pk), "title": mission.title, "state": mission.state,
        "overdue": missions.is_overdue(mission),
        "due_at": mission.due_at.isoformat() if mission.due_at else None,
        "lead": mission.lead_membership.user.display_name if mission.lead_membership_id else None,
        "version": mission.version,
    }  # fmt: skip


def get_agenda(ctx, args):
    events = agenda.list_events(ctx.actor, organization_id=ctx.organization_id, start=args["from"], end=args["to"])
    return {"events": [_event_row(e) for e in events.order_by("start_at")[:MAX_ROWS]]}


def get_missions(ctx, args):
    filters = {"organization": ctx.organization_id, "state": args.get("state"), "assignee": args.get("assignee"),
               "overdue": args.get("overdue")}  # fmt: skip
    rows = missions.list_missions(ctx.actor, filters).order_by("-updated_at")[:MAX_ROWS]
    return {"missions": [_mission_row(m) for m in rows]}


def get_mission_status(ctx, args):
    mission = missions.get_mission(ctx.actor, args["mission_id"])
    row = _mission_row(mission)
    row["assignments"] = [
        {
            "id": str(a.pk),
            "target": a.membership.user.display_name if a.membership_id else a.team.name,
            # Absence de réponse, refus et délai dépassé restent distincts (US-08).
            "response": a.response,
            "is_lead_target": a.is_lead_target,
            "due_at": a.due_at.isoformat() if a.due_at else None,
        }
        for a in missions.visible_assignments(ctx.actor, mission)
    ]
    if mission.event_id:
        row["event"] = _event_row(mission.event)
    return row


def find_people(ctx, args):
    """Personnes, équipes et contacts visibles de l'acteur. Plusieurs résultats : l'assistant doit proposer
    un choix, jamais choisir seul (8.6)."""
    query = args["query"].strip()
    members = (
        access.visible_memberships(ctx.membership)
        .filter(status="active", user__full_name__icontains=query)
        .select_related("user")
        .prefetch_related("team_links__team")[:10]
    )
    teams = Team.objects.filter(organization_id=ctx.organization_id, name__icontains=query)
    led = Team.objects.filter(
        organization_id=ctx.organization_id,
        members__is_lead=True,
        members__membership__user__full_name__icontains=query,
    )
    if ctx.membership.role == Role.EXTERNAL:
        mine = list(access.team_ids(ctx.membership))
        teams, led = teams.filter(pk__in=mine), led.filter(pk__in=mine)
    contacts = [] if ctx.membership.role == Role.EXTERNAL else Contact.objects.filter(
        organization_id=ctx.organization_id, name__icontains=query
    )[:10]  # fmt: skip
    return {
        "members": [
            {"membership_id": str(m.pk), "name": m.user.display_name[:80], "role": m.role,
             "teams": [link.team.name[:80] for link in m.team_links.all()]}
            for m in members
        ],
        "teams": [
            {"team_id": str(t.pk), "name": t.name[:80], "is_partner": t.is_partner}
            for t in (teams | led).distinct()[:10]
        ],
        "contacts": [{"contact_id": str(c.pk), "name": c.name[:80]} for c in contacts],
    }  # fmt: skip


def check_availability(ctx, args):
    busy = agenda.availability(ctx.actor, args["membership_ids"], args["start_at"], args["end_at"])
    return {
        "busy": [
            {"membership_id": str(s["membership_id"]), "start_at": s["start_at"].isoformat(),
             "end_at": s["end_at"].isoformat()}
            for s in busy
        ],
        # Les agendas externes ne sont pas connus : jamais « libre ».
        "note": "Créneaux occupés connus de NYSAS uniquement. Sans créneau occupé : dire « sans conflit dans NYSAS ».",
    }  # fmt: skip


# --- Outils d'écriture ---------------------------------------------------------------------------------------


def _resolve_event(ctx, args):
    """`event_ref` désigne un événement créé par une action précédente du même groupe."""
    ref = args.get("event_ref")
    if ref:
        if ref not in ctx.refs or ctx.refs[ref]._meta.db_table != "event":
            raise ValidationFailed(fields={"event_ref": [f"« {ref} » ne désigne pas un événement créé plus haut."]})
        return ctx.refs[ref]
    if args.get("event_id"):
        return agenda.get_event(ctx.actor, args["event_id"])
    return None


def create_event(ctx, args):
    event, conflicts, suggestion = agenda.create_event(
        ctx.actor,
        {
            "organization_id": ctx.organization_id,
            "title": args["title"],
            "description": args.get("description") or "",
            "start_at": args["start_at"],
            "end_at": args["end_at"],
            "timezone": args.get("timezone") or ctx.tz,
            "location": args.get("location") or "",
            "visibility": args.get("visibility") or "organization",
            "participants": args.get("participants") or [],
        },
        via=ctx.via,
    )
    for conflict in conflicts:
        ctx.conflicts.append({**conflict, "start_at": conflict["start_at"].isoformat(),
                              "end_at": conflict["end_at"].isoformat()})  # fmt: skip
    if conflicts and suggestion:
        ctx.warnings.append(
            "Ce créneau chevauche un autre rendez-vous. Créneau sans conflit dans NYSAS : "
            + spell_range(suggestion["start_at"], suggestion["end_at"], event.timezone) + "."
        )  # fmt: skip
    if not event.location:
        ctx.warnings.append("Lieu non précisé.")
    where = f", {event.location}" if event.location else ""
    summary = f"Événement « {event.title} » : {spell_range(event.start_at, event.end_at, event.timezone)}{where}."
    return event, summary


def update_event(ctx, args):
    fields = {k: v for k, v in args.items() if k not in ("event_id", "version") and v is not None}
    if not fields:
        raise ValidationFailed("Aucun champ à modifier.")
    event, conflicts, _, important = agenda.update_event(
        ctx.actor, args["event_id"], fields, args["version"], via=ctx.via
    )
    ctx.conflicts.extend(
        {**c, "start_at": c["start_at"].isoformat(), "end_at": c["end_at"].isoformat()} for c in conflicts
    )
    summary = (
        f"Modification de l'événement « {event.title} » : {spell_range(event.start_at, event.end_at, event.timezone)}."
    )
    if important:
        summary += " Les personnes concernées devront reconfirmer."
    return event, summary


def cancel_event(ctx, args):
    event = agenda.cancel_event(
        ctx.actor, args["event_id"], reason=args.get("reason") or "", version=args["version"], via=ctx.via
    )
    return event, f"Annulation de l'événement « {event.title} » du {spell_moment(event.start_at, event.timezone)}."


def schedule_reminder(ctx, args):
    event = _resolve_event(ctx, args)
    data = {
        "event_id": event.pk if event else None,
        "mission_id": args.get("mission_id"),
        "text": args.get("text") or "",
        "remind_at": args.get("remind_at"),
        "day_before_time": args.get("day_before_time"),
        "offset_minutes": args.get("offset_minutes"),
    }
    reminder = agenda.create_reminder(ctx.actor, data, via=ctx.via)
    return reminder, f"Rappel le {spell_moment(reminder.remind_at, ctx.tz)}."


def update_reminder(ctx, args):
    reminder = agenda.update_reminder(ctx.actor, args["reminder_id"], {"remind_at": args.get("remind_at")}, via=ctx.via)
    return reminder, f"Déplacement du rappel au {spell_moment(reminder.remind_at, ctx.tz)}."


def cancel_reminder(ctx, args):
    reminder = agenda._own_reminder(ctx.actor, args["reminder_id"])
    agenda.cancel_reminder(ctx.actor, reminder.pk, via=ctx.via)
    return reminder, f"Annulation du rappel du {spell_moment(reminder.remind_at, ctx.tz)}."


def _target_name(ctx, target):
    if target.get("team_id"):
        team = Team.objects.filter(pk=target["team_id"], organization_id=ctx.organization_id).first()
        return f"l'équipe {team.name}" if team else "une équipe"
    row = access.visible_memberships(ctx.membership).filter(pk=target["membership_id"]).select_related("user").first()
    return row.user.display_name if row else "une personne"


def create_mission(ctx, args):
    event = _resolve_event(ctx, args)
    mission = missions.create_mission(
        ctx.actor,
        ctx.organization_id,
        {
            "title": args["title"],
            "brief": args["brief"],
            "location": args.get("location") or "",
            "event_id": event.pk if event else None,
            "due_at": args.get("due_at"),
            "response_due_at": args.get("response_due_at"),
            "priority": args.get("priority") or "normal",
            "target": args["target"],
            "send": True,
        },
        via=ctx.via,
    )
    return mission, f"Mission « {mission.title} », demandée à {_target_name(ctx, args['target'])}."


def update_mission(ctx, args):
    fields = {k: v for k, v in args.items() if k not in ("mission_id", "version") and v is not None}
    if not fields:
        raise ValidationFailed("Aucun champ à modifier.")
    mission = missions.update_mission(ctx.actor, args["mission_id"], fields, args["version"], via=ctx.via)
    return mission, f"Modification de la mission « {mission.title} »."


def cancel_mission(ctx, args):
    mission = missions.transition(
        ctx.actor,
        args["mission_id"],
        "cancelled",
        reason=args.get("reason") or "",
        version=args["version"],
        via=ctx.via,
    )
    return mission, f"Annulation de la mission « {mission.title} » ; les personnes affectées seront informées."


def assign_collaborator(ctx, args):
    assignment = missions.add_assignment(
        ctx.actor, args["mission_id"], membership_id=args.get("membership_id"), team_id=args.get("team_id"),
        via=ctx.via,
    )  # fmt: skip
    return assignment, f"Affectation de {_target_name(ctx, args)} à la mission « {assignment.mission.title} »."


def send_nudge(ctx, args):
    assignment = missions.send_nudge(ctx.actor, args["assignment_id"], via=ctx.via)
    return assignment, f"Relance pour la mission « {assignment.mission.title} »."


# --- Registre ------------------------------------------------------------------------------------------------

Text = serializers.CharField
Moment = serializers.DateTimeField
Id = serializers.UUIDField
Version = serializers.IntegerField


@dataclass
class Tool:
    name: str
    description: str
    risk: str
    args: type
    run: callable

    def risk_for(self, arguments) -> str:
        # Un événement avec participants est « collaboratif » ; sans participant, « réversible » (8.4).
        if self.name == "create_event":
            return COLLABORATIVE if arguments.get("participants") else REVERSIBLE
        return self.risk

    @property
    def is_read(self):
        return self.risk == READ


def _tool(name, description, risk, run, /, **fields):
    return Tool(name, description, risk, args_class(f"{name.title().replace('_', '')}Args", **fields), run)


EVENT_REF = "Référence (act1, act2…) d'un événement créé par une action précédente de la même réponse."
TOOLS = {
    t.name: t
    for t in [
        _tool("get_agenda", "Lit les événements visibles entre deux instants.", READ, get_agenda,
              **{"from": Moment(), "to": Moment()}),
        _tool("get_missions", "Liste les missions visibles, avec filtres.", READ, get_missions,
              state=opt(serializers.ChoiceField, choices=missions.State.choices), assignee=opt(Id),
              overdue=opt(serializers.BooleanField)),
        _tool("get_mission_status", "Donne l'état d'une mission et les réponses des personnes affectées.", READ,
              get_mission_status, mission_id=Id()),
        _tool("find_people", "Cherche une personne, une équipe ou un contact par son nom.", READ, find_people,
              query=Text(max_length=100)),
        _tool("check_availability", "Créneaux occupés de membres, connus de NYSAS seulement.", READ,
              check_availability, membership_ids=serializers.ListField(child=Id(), allow_empty=False, max_length=20),
              start_at=Moment(), end_at=Moment()),
        _tool("create_event", "Crée un événement dans l'agenda de l'organisation.", REVERSIBLE, create_event,
              title=Text(max_length=200), start_at=Moment(), end_at=Moment(),
              timezone=opt(Text, validators=[validate_timezone], help_text="Nom IANA, ex. Europe/Brussels."),
              location=opt(Text, max_length=300, allow_blank=True), description=opt(Text, allow_blank=True),
              participants=Participant(many=True, required=False),
              visibility=opt(serializers.ChoiceField, choices=["private", "organization", "participants"])),
        _tool("update_event", "Modifie un événement. Changer date, heure, durée ou lieu demande une reconfirmation.",
              IMPACT, update_event, event_id=Id(), version=Version(), title=opt(Text, max_length=200),
              start_at=opt(Moment), end_at=opt(Moment), location=opt(Text, max_length=300, allow_blank=True),
              description=opt(Text, allow_blank=True)),
        _tool("cancel_event", "Annule un événement.", IMPACT, cancel_event, event_id=Id(), version=Version(),
              reason=opt(Text, max_length=500)),
        _tool("schedule_reminder", "Programme un rappel pour l'utilisateur. « La veille » : day_before_time.",
              REVERSIBLE, schedule_reminder, event_ref=opt(Text, max_length=16, help_text=EVENT_REF),
              event_id=opt(Id), mission_id=opt(Id), text=opt(Text, max_length=300), remind_at=opt(Moment),
              day_before_time=opt(serializers.TimeField, help_text="Heure locale la veille de l'événement, ex. 18:00."),
              offset_minutes=opt(serializers.IntegerField, min_value=0)),
        _tool("update_reminder", "Déplace un rappel.", REVERSIBLE, update_reminder, reminder_id=Id(),
              remind_at=Moment()),
        _tool("cancel_reminder", "Annule un rappel.", REVERSIBLE, cancel_reminder, reminder_id=Id()),
        _tool("create_mission", "Crée une mission et envoie la demande à une personne ou à une équipe.",
              COLLABORATIVE, create_mission, title=Text(max_length=200), brief=Text(), target=Target(),
              event_ref=opt(Text, max_length=16, help_text=EVENT_REF), event_id=opt(Id), due_at=opt(Moment),
              response_due_at=opt(Moment), location=opt(Text, max_length=300),
              priority=opt(serializers.ChoiceField, choices=["low", "normal", "high", "urgent"])),
        _tool("update_mission", "Modifie le contenu d'une mission.", IMPACT, update_mission, mission_id=Id(),
              version=Version(), title=opt(Text, max_length=200), brief=opt(Text), location=opt(Text, max_length=300),
              due_at=opt(Moment), priority=opt(serializers.ChoiceField, choices=["low", "normal", "high", "urgent"])),
        _tool("cancel_mission", "Annule une mission.", IMPACT, cancel_mission, mission_id=Id(), version=Version(),
              reason=opt(Text, max_length=500)),
        _tool("assign_collaborator", "Affecte une personne ou une équipe à une mission existante.", COLLABORATIVE,
              assign_collaborator, mission_id=Id(), membership_id=opt(Id), team_id=opt(Id)),
        _tool("send_nudge", "Relance une personne qui n'a pas encore répondu.", COLLABORATIVE, send_nudge,
              assignment_id=Id()),
    ]
}  # fmt: skip

# Pseudo-outil : le modèle l'appelle quand une donnée manque ou est ambiguë. Rien n'est créé.
ASK_USER = "ask_user"
AskUserArgs = args_class(
    "AskUserArgs",
    question=Text(max_length=500),
    missing=serializers.ListField(
        child=Text(max_length=60), required=False, help_text="Données manquantes, ex. event.end_at."
    ),
)


def default_day_before_time() -> time:
    hour, minute = settings.NYSAS["REMINDER_DAY_BEFORE_TIME"].split(":")
    return time(int(hour), int(minute))


# --- Schémas JSON transmis au modèle -------------------------------------------------------------------------


def _field_schema(f):
    if isinstance(f, serializers.ListSerializer):
        schema = {"type": "array", "items": json_schema(f.child)}
    elif isinstance(f, serializers.Serializer):
        schema = json_schema(f)
    elif isinstance(f, serializers.ListField):
        schema = {"type": "array", "items": _field_schema(f.child)}
    elif isinstance(f, serializers.ChoiceField):
        schema = {"type": "string", "enum": list(f.choices)}
    elif isinstance(f, serializers.BooleanField):
        schema = {"type": "boolean"}
    elif isinstance(f, serializers.IntegerField):
        schema = {"type": "integer"}
    elif isinstance(f, serializers.DateTimeField):
        schema = {"type": "string", "format": "date-time", "description": "ISO 8601 avec décalage horaire."}
    elif isinstance(f, serializers.TimeField):
        schema = {"type": "string", "description": "HH:MM"}
    elif isinstance(f, serializers.UUIDField):
        schema = {"type": "string", "format": "uuid"}
    else:
        schema = {"type": "string"}
    if f.help_text:
        schema["description"] = str(f.help_text)
    return schema


def json_schema(serializer) -> dict:
    serializer = serializer() if isinstance(serializer, type) else serializer
    fields = serializer.fields
    return {
        "type": "object",
        "properties": {name: _field_schema(f) for name, f in fields.items()},
        "required": [name for name, f in fields.items() if f.required],
        "additionalProperties": False,
    }


def tool_schemas() -> list[dict]:
    schemas = [
        {"name": t.name, "description": t.description, "input_schema": json_schema(t.args)} for t in TOOLS.values()
    ]
    schemas.append(
        {
            "name": ASK_USER,
            "description": "Pose une question à l'utilisateur quand une donnée manque ou est ambiguë.",
            "input_schema": json_schema(AskUserArgs),
        }
    )
    return schemas
