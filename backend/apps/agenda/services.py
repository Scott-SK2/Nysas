"""Agenda : événements, participants, conflits, disponibilités, rappels (cahier 6.5)."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit import services as audit
from apps.notifications import services as notifications
from apps.organizations import access
from apps.organizations.models import Contact, Membership, Role
from common.errors import Forbidden, NotFound, ValidationFailed, VersionConflict
from common.time import day_before_at, overlaps

from .models import Availability, Event, EventParticipant, Reminder
from .signals import event_cancelled, event_important_change

IMPORTANT_FIELDS = ("start_at", "end_at", "location")

# --- Visibilité ----------------------------------------------------------------------------------------------


def visible_events(actor):
    """Événements que l'acteur peut lire en détail. Les événements privés d'autrui n'en font jamais partie :
    ils n'apparaissent que comme créneaux « occupé »."""
    from apps.missions.services import visible_missions

    memberships = access.active_memberships(actor)
    internal_orgs = memberships.exclude(role=Role.EXTERNAL).values("organization_id")
    admin_orgs = memberships.filter(role__in=access.PRIVILEGED_ROLES).values("organization_id")
    as_participant = EventParticipant.objects.filter(membership__in=memberships).values("event_id")
    through_mission = visible_missions(actor).filter(event__isnull=False).values("event_id")
    return Event.objects.filter(
        Q(owner=actor)
        | Q(organization_id__in=internal_orgs, visibility=Event.Visibility.ORGANIZATION)
        | Q(organization_id__in=admin_orgs, visibility=Event.Visibility.PARTICIPANTS)
        | Q(pk__in=as_participant)
        | Q(pk__in=through_mission)
    )


def get_event(actor, event_id, *, for_update=False):
    qs = visible_events(actor)
    if for_update:
        qs = qs.select_for_update(of=("self",))
    event = qs.filter(pk=event_id).first()
    if event is None:
        raise NotFound()
    return event


def list_events(actor, *, organization_id=None, start=None, end=None):
    qs = visible_events(actor)
    if organization_id:
        access.membership_for(actor, organization_id)
        qs = qs.filter(organization_id=organization_id)
    if start:
        qs = qs.filter(end_at__gt=start)
    if end:
        qs = qs.filter(start_at__lt=end)
    return qs.prefetch_related("participants__membership__user", "participants__contact")


def _can_edit(actor, event) -> bool:
    if event.owner_id == actor.pk:
        return True
    if event.organization_id is None or event.visibility == Event.Visibility.PRIVATE:
        return False
    membership = access.active_memberships(actor).filter(organization_id=event.organization_id).first()
    return membership is not None and access.is_admin(membership)


# --- Conflits ------------------------------------------------------------------------------------------------


def _busy_slots(user_ids, start, end, *, exclude_event_id=None):
    """Créneaux occupés de ces utilisateurs, toutes organisations confondues : (user_id, début, fin, événement)."""
    slots = []
    events = Event.objects.filter(status=Event.Status.SCHEDULED, start_at__lt=end, end_at__gt=start)
    if exclude_event_id:
        events = events.exclude(pk=exclude_event_id)
    for event in events.filter(owner_id__in=user_ids):
        slots.append((event.owner_id, event.start_at, event.end_at, event))
    participations = (
        EventParticipant.objects.filter(event__in=events, membership__user_id__in=user_ids)
        .exclude(response=EventParticipant.Response.DECLINED)
        .select_related("event", "membership")
    )
    for p in participations:
        if p.event.owner_id != p.membership.user_id:
            slots.append((p.membership.user_id, p.event.start_at, p.event.end_at, p.event))
    declared = Availability.objects.filter(
        membership__user_id__in=user_ids, kind=Availability.Kind.BUSY, start_at__lt=end, end_at__gt=start
    ).select_related("membership")
    for a in declared:
        slots.append((a.membership.user_id, a.start_at, a.end_at, None))
    return slots


def find_conflicts(actor, user_ids, start, end, *, exclude_event_id=None):
    """Un conflit est un avertissement, jamais un refus. L'événement privé d'autrui s'affiche « occupé »,
    sans titre ni lieu."""
    slots = _busy_slots(user_ids, start, end, exclude_event_id=exclude_event_id)
    readable = set(visible_events(actor).filter(pk__in=[s[3].pk for s in slots if s[3]]).values_list("pk", flat=True))
    conflicts = []
    for user_id, slot_start, slot_end, event in slots:
        entry = {"user_id": str(user_id), "start_at": slot_start, "end_at": slot_end, "busy": True}
        if event is not None and event.pk in readable:
            entry.update(event_id=str(event.pk), title=event.title)
        conflicts.append(entry)
    return conflicts


def suggest_slot(user_ids, start, end, *, exclude_event_id=None, horizon_days=7):
    """Premier créneau de même durée sans conflit dans NYSAS (les agendas externes ne sont pas connus)."""
    duration = end - start
    horizon = start + timedelta(days=horizon_days)
    slots = sorted(_busy_slots(user_ids, start, horizon, exclude_event_id=exclude_event_id), key=lambda s: s[1])
    candidate = start
    for _, slot_start, slot_end, _ in slots:
        if overlaps(candidate, candidate + duration, slot_start, slot_end):
            candidate = slot_end
    if candidate == start or candidate + duration > horizon:
        return None
    return {"start_at": candidate, "end_at": candidate + duration}


def _conflict_report(actor, event):
    user_ids = {event.owner_id} | set(
        event.participants.filter(membership__isnull=False).values_list("membership__user_id", flat=True)
    )
    conflicts = find_conflicts(actor, user_ids, event.start_at, event.end_at, exclude_event_id=event.pk)
    suggestion = None
    if conflicts:
        suggestion = suggest_slot(user_ids, event.start_at, event.end_at, exclude_event_id=event.pk)
    return conflicts, suggestion


# --- Écritures -----------------------------------------------------------------------------------------------


def _resolve_participants(membership, participants):
    """Les participants doivent être visibles de l'acteur et appartenir à l'organisation de l'événement."""
    rows = []
    for item in participants or []:
        if item.get("membership_id"):
            target = (
                access.visible_memberships(membership)
                .filter(pk=item["membership_id"], status=Membership.Status.ACTIVE)
                .select_related("user")
                .first()
            )
            if target is None:
                raise ValidationFailed(fields={"participants": ["Membre inconnu dans cette organisation."]})
            rows.append({"membership": target})
        else:
            contact = Contact.objects.filter(
                pk=item.get("contact_id"), organization_id=membership.organization_id
            ).first()
            if contact is None:
                raise ValidationFailed(fields={"participants": ["Contact inconnu dans cette organisation."]})
            rows.append({"contact": contact})
    return rows


@transaction.atomic
def create_event(actor, data: dict, *, via="ui"):
    organization_id = data.get("organization_id")
    participants = []
    visibility = data.get("visibility") or Event.Visibility.PRIVATE
    if organization_id:
        membership = access.require_capability(actor, organization_id, "event.create")
        participants = _resolve_participants(membership, data.get("participants"))
    else:
        if data.get("participants"):
            raise ValidationFailed(fields={"participants": ["Un événement personnel n'a pas de participants."]})
        visibility = Event.Visibility.PRIVATE
    if data["end_at"] <= data["start_at"]:
        raise ValidationFailed(fields={"end_at": ["La fin doit suivre le début."]})
    event = Event.objects.create(
        organization_id=organization_id,
        owner=actor,
        title=data["title"],
        description=data.get("description", ""),
        start_at=data["start_at"],
        end_at=data["end_at"],
        timezone=data.get("timezone") or actor.timezone,
        location=data.get("location", ""),
        visibility=visibility,
    )
    for row in participants:
        participant = EventParticipant.objects.create(event=event, **row)
        if participant.membership_id and participant.membership.user_id != actor.pk:
            notifications.notify(
                participant.membership.user, "event.invitation", obj=event, dedup_key=f"event:{event.pk}:invited"
            )
    audit.record(actor, "event.create", event, via=via)
    conflicts, suggestion = _conflict_report(actor, event)
    return event, conflicts, suggestion


def _participant_users(event, exclude=None):
    users = [
        p.membership.user
        for p in event.participants.filter(membership__isnull=False).select_related("membership__user")
    ]
    return [u for u in users if exclude is None or u.pk != exclude.pk]


@transaction.atomic
def update_event(actor, event_id, data: dict, version: int, *, via="ui"):
    event = get_event(actor, event_id, for_update=True)
    if not _can_edit(actor, event):
        raise Forbidden()
    if event.version != version:
        raise VersionConflict(fields={"current_version": event.version})
    if event.status == Event.Status.CANCELLED:
        raise ValidationFailed("Événement annulé.")
    changes = {}
    for field in ("title", "description", "start_at", "end_at", "timezone", "location", "visibility"):
        if field in data and getattr(event, field) != data[field]:
            changes[field] = [str(getattr(event, field)), str(data[field])]
            setattr(event, field, data[field])
    if not changes:
        return event, [], None, False
    if event.end_at <= event.start_at:
        raise ValidationFailed(fields={"end_at": ["La fin doit suivre le début."]})
    if event.organization_id is None and event.visibility != Event.Visibility.PRIVATE:
        raise ValidationFailed(fields={"visibility": ["Un événement personnel reste privé."]})
    event.version += 1
    event.save()
    important = any(field in changes for field in IMPORTANT_FIELDS)
    audit.record(actor, "event.update", event, via=via, changes={**changes, "important": important})
    if important:
        recalculate_reminders(event)
        notifications.notify_many(
            _participant_users(event, exclude=actor),
            "event.changed",
            obj=event,
            dedup_key=f"event:{event.pk}:changed:v{event.version}",
        )
        event_important_change.send(sender=Event, event=event, actor=actor)
    conflicts, suggestion = _conflict_report(actor, event)
    return event, conflicts, suggestion, important


@transaction.atomic
def cancel_event(actor, event_id, *, reason="", version=None, via="ui"):
    event = get_event(actor, event_id, for_update=True)
    if not _can_edit(actor, event):
        raise Forbidden()
    if version is not None and event.version != version:
        raise VersionConflict(fields={"current_version": event.version})
    if event.status == Event.Status.CANCELLED:
        return event
    event.status = Event.Status.CANCELLED
    event.version += 1
    event.save(update_fields=["status", "version", "updated_at"])
    event.reminders.filter(status=Reminder.Status.SCHEDULED).update(
        status=Reminder.Status.CANCELLED, updated_at=timezone.now()
    )
    audit.record(actor, "event.cancel", event, via=via, changes={"reason": reason})
    notifications.notify_many(
        _participant_users(event, exclude=actor), "event.cancelled", obj=event, dedup_key=f"event:{event.pk}:cancelled"
    )
    # Les missions liées ne sont pas annulées : leur demandeur est invité à décider.
    event_cancelled.send(sender=Event, event=event, actor=actor)
    return event


@transaction.atomic
def respond_to_event(actor, event_id, response: str):
    event = get_event(actor, event_id)
    participant = (
        EventParticipant.objects.select_for_update()
        .filter(event=event, membership__in=access.active_memberships(actor))
        .first()
    )
    if participant is None:
        raise Forbidden("Vous n'êtes pas invité à cet événement.")
    if participant.response != response:
        participant.response = response
        participant.responded_at = timezone.now()
        participant.save(update_fields=["response", "responded_at", "updated_at"])
        audit.record(actor, "event.respond", event, changes={"response": response})
        if event.owner_id != actor.pk:
            notifications.notify(
                event.owner,
                "event.response",
                obj=event,
                dedup_key=f"event:{event.pk}:response:{participant.pk}:{response}:v{event.version}",
            )
    return participant


# --- Disponibilités ------------------------------------------------------------------------------------------


def availability(actor, membership_ids, start, end):
    """Créneaux occupés de membres visibles, sans aucun détail."""
    if end <= start:
        raise ValidationFailed(fields={"to": ["La fin doit suivre le début."]})
    targets = list(Membership.objects.filter(pk__in=membership_ids, status=Membership.Status.ACTIVE))
    if len(targets) != len(set(membership_ids)):
        raise NotFound()
    mine = {m.organization_id: m for m in access.active_memberships(actor)}
    for target in targets:
        my_membership = mine.get(target.organization_id)
        if my_membership is None or not access.visible_memberships(my_membership).filter(pk=target.pk).exists():
            raise NotFound()
    by_user = {t.user_id: t.pk for t in targets}
    slots = _busy_slots(set(by_user), start, end)
    return sorted(
        (
            {"membership_id": by_user[user_id], "start_at": max(s, start), "end_at": min(e, end)}
            for user_id, s, e, _ in slots
        ),
        key=lambda slot: slot["start_at"],
    )


@transaction.atomic
def declare_availability(actor, organization_id, start, end, kind):
    membership = access.membership_for(actor, organization_id)
    if end <= start:
        raise ValidationFailed(fields={"end_at": ["La fin doit suivre le début."]})
    return Availability.objects.create(membership=membership, start_at=start, end_at=end, kind=kind)


@transaction.atomic
def delete_availability(actor, availability_id):
    deleted, _ = Availability.objects.filter(
        pk=availability_id, membership__in=access.active_memberships(actor)
    ).delete()
    if not deleted:
        raise NotFound()


# --- Rappels -------------------------------------------------------------------------------------------------


def _compute_remind_at(reminder: Reminder):
    if reminder.event_id and reminder.day_before_time is not None:
        return day_before_at(reminder.event.start_at, reminder.event.timezone, reminder.day_before_time)
    if reminder.event_id and reminder.offset_minutes is not None:
        return reminder.event.start_at - timedelta(minutes=reminder.offset_minutes)
    return reminder.remind_at


def list_reminders(actor):
    return Reminder.objects.filter(user=actor).exclude(status=Reminder.Status.CANCELLED)


@transaction.atomic
def create_reminder(actor, data: dict, *, via="ui"):
    """Un rappel appartient à celui qui le crée. Il vise un événement ou une mission visibles, ou un texte."""
    from apps.missions.services import get_mission

    event = get_event(actor, data["event_id"]) if data.get("event_id") else None
    mission = get_mission(actor, data["mission_id"]) if data.get("mission_id") else None
    if event and mission:
        raise ValidationFailed("Un rappel vise un événement ou une mission, pas les deux.")
    if not (event or mission or data.get("text")):
        raise ValidationFailed(fields={"text": ["Précisez un événement, une mission ou un texte."]})
    relative = data.get("offset_minutes") is not None or data.get("day_before_time") is not None
    if relative and event is None:
        raise ValidationFailed(fields={"event_id": ["Un rappel relatif exige un événement."]})
    if not relative and data.get("remind_at") is None:
        raise ValidationFailed(fields={"remind_at": ["Obligatoire."]})
    reminder = Reminder(
        user=actor,
        event=event,
        mission=mission,
        text=data.get("text", ""),
        remind_at=data.get("remind_at") or timezone.now(),
        offset_minutes=data.get("offset_minutes"),
        day_before_time=data.get("day_before_time"),
    )
    reminder.remind_at = _compute_remind_at(reminder)
    reminder.save()
    audit.record(
        actor, "reminder.create", reminder, via=via, organization_id=getattr(event or mission, "organization_id", None)
    )
    return reminder


def _own_reminder(actor, reminder_id):
    reminder = Reminder.objects.select_for_update().filter(pk=reminder_id, user=actor).first()
    if reminder is None:
        raise NotFound()
    return reminder


@transaction.atomic
def update_reminder(actor, reminder_id, data: dict, *, via="ui"):
    reminder = _own_reminder(actor, reminder_id)
    if reminder.status != Reminder.Status.SCHEDULED:
        raise ValidationFailed("Ce rappel n'est plus programmé.")
    if "text" in data:
        reminder.text = data["text"]
    if data.get("remind_at") is not None:
        reminder.remind_at, reminder.offset_minutes, reminder.day_before_time = data["remind_at"], None, None
    reminder.save()
    audit.record(actor, "reminder.update", reminder, via=via)
    return reminder


@transaction.atomic
def cancel_reminder(actor, reminder_id, *, via="ui"):
    reminder = _own_reminder(actor, reminder_id)
    if reminder.status == Reminder.Status.SCHEDULED:
        reminder.status = Reminder.Status.CANCELLED
        reminder.save(update_fields=["status", "updated_at"])
        audit.record(actor, "reminder.cancel", reminder, via=via)


def recalculate_reminders(event):
    """Après un changement important : les rappels relatifs suivent l'événement."""
    relative = event.reminders.filter(status=Reminder.Status.SCHEDULED).filter(
        Q(offset_minutes__isnull=False) | Q(day_before_time__isnull=False)
    )
    for reminder in relative.select_related("event"):
        reminder.event = event
        reminder.remind_at = _compute_remind_at(reminder)
        reminder.save(update_fields=["remind_at", "updated_at"])


def send_due_reminders(batch=200) -> int:
    """Envoie les rappels échus, une seule fois : verrou SKIP LOCKED et clé de déduplication.

    Un rappel manqué de plus de 2 heures apparaît dans le centre, marqué « en retard », sans push."""
    now = timezone.now()
    max_lateness = timedelta(minutes=settings.NYSAS["REMINDER_MAX_LATENESS_MINUTES"])
    with transaction.atomic():
        due = list(
            Reminder.objects.select_for_update(skip_locked=True, of=("self",))
            .filter(status=Reminder.Status.SCHEDULED, remind_at__lte=now)
            .select_related("user", "event", "mission")
            .order_by("remind_at")[:batch]
        )
        for reminder in due:
            target = reminder.event or reminder.mission
            notifications.notify(
                reminder.user,
                "reminder.due",
                obj=reminder,
                organization_id=getattr(target, "organization_id", None),
                dedup_key=f"reminder:{reminder.pk}",
                payload={
                    "late": now - reminder.remind_at > max_lateness,
                    "event_id": str(reminder.event_id) if reminder.event_id else None,
                    "mission_id": str(reminder.mission_id) if reminder.mission_id else None,
                },
            )
            reminder.status = Reminder.Status.SENT
            reminder.save(update_fields=["status", "updated_at"])
    return len(due)


def cancel_reminders_for_mission(mission_id):
    """Appelé par le service des missions à l'annulation : la table reminder reste écrite par cette app."""
    Reminder.objects.filter(mission_id=mission_id, status=Reminder.Status.SCHEDULED).update(
        status=Reminder.Status.CANCELLED, updated_at=timezone.now()
    )
