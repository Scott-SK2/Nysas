"""Effets, sur les missions, d'écritures faites par d'autres apps. Exécutés dans leur transaction."""

from django.dispatch import receiver
from django.utils import timezone

from apps.agenda.signals import event_cancelled, event_important_change
from apps.audit import services as audit
from apps.notifications import services as notifications
from apps.organizations import access
from apps.organizations.models import Membership
from apps.organizations.signals import membership_revoked

from . import services
from .models import CLOSED_STATES, Mission, MissionAssignment, State

R = MissionAssignment.Response


def _open_missions(**filters):
    return (
        Mission.objects.select_for_update(of=("self",))
        .filter(**filters)
        .exclude(state__in=(State.DRAFT, *CLOSED_STATES))
        .select_related("event", "requester")
    )


@receiver(event_important_change)
def on_event_important_change(sender, event, actor, **kwargs):
    for mission in _open_missions(event=event):
        mission.event = event
        mission.version += 1
        services._apply_important_change(mission)
        mission.save()
        audit.record(None, "mission.important_change", mission, changes={"event_id": str(event.pk)})


@receiver(event_cancelled)
def on_event_cancelled(sender, event, actor, **kwargs):
    for mission in _open_missions(event=event):
        notifications.notify(
            mission.requester, "mission.event_cancelled", obj=mission, dedup_key=f"mission:{mission.pk}:event_cancelled"
        )


@receiver(membership_revoked)
def on_membership_revoked(sender, membership, actor, **kwargs):
    """Les missions ouvertes du membre révoqué sont signalées ; celles qu'il portait attendent un responsable."""
    now = timezone.now()
    stamp = int(now.timestamp())
    for mission in _open_missions(lead_membership=membership):
        if mission.state in services.REVERTIBLE_STATES:
            services._revert_to_awaiting(mission)
        notifications.notify(
            mission.requester,
            "mission.lead_revoked",
            obj=mission,
            dedup_key=f"mission:{mission.pk}:lead_revoked:{stamp}",
        )
        audit.record(None, "mission.lead_revoked", mission, changes={"membership_id": str(membership.pk)})
    # Demande d'équipe qu'il avait acceptée : elle redevient ouverte aux autres membres de l'équipe.
    taken = MissionAssignment.objects.filter(
        removed_at__isnull=True, team__isnull=False, responded_by=membership, response=R.ACCEPTED
    ).select_related("mission__event", "team")
    for assignment in taken:
        if assignment.mission.state not in (State.DRAFT, *CLOSED_STATES):
            assignment.response, assignment.responded_by, assignment.responded_at = R.RECONFIRM, None, None
            services._send_assignment(assignment, assignment.mission, now)
    theirs = MissionAssignment.objects.filter(removed_at__isnull=True).filter(membership=membership)
    for assignment in theirs.exclude(response=R.DECLINED).select_related("mission__requester"):
        mission = assignment.mission
        assignment.response, assignment.response_reason = R.DECLINED, "Membre révoqué"
        assignment.responded_at = now
        assignment.save()
        if mission.state not in (State.DRAFT, *CLOSED_STATES):
            notifications.notify(
                mission.requester,
                "assignment.declined",
                obj=mission,
                dedup_key=f"assignment:{assignment.pk}:revoked",
                payload={"assignment_id": str(assignment.pk)},
            )
    # Missions qu'il avait demandées : les administrateurs sont prévenus pour reprendre la main.
    requested = _open_missions(organization_id=membership.organization_id, requester_id=membership.user_id)
    if requested.exists():
        admins = Membership.objects.filter(
            organization_id=membership.organization_id,
            status=Membership.Status.ACTIVE,
            role__in=access.PRIVILEGED_ROLES,
        ).select_related("user")
        for mission in requested:
            notifications.notify_many(
                [m.user for m in admins],
                "mission.requester_revoked",
                obj=mission,
                dedup_key=f"mission:{mission.pk}:requester_revoked",
            )
