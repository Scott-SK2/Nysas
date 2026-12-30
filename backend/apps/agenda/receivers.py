from django.db.models import Q
from django.dispatch import receiver
from django.utils import timezone

from apps.organizations.signals import membership_revoked

from .models import Reminder


@receiver(membership_revoked)
def cancel_reminders_of_revoked_member(sender, membership, actor, **kwargs):
    """Un membre révoqué ne reçoit plus de rappel sur les événements et missions de l'organisation."""
    Reminder.objects.filter(user_id=membership.user_id, status=Reminder.Status.SCHEDULED).filter(
        Q(event__organization_id=membership.organization_id) | Q(mission__organization_id=membership.organization_id)
    ).update(status=Reminder.Status.CANCELLED, updated_at=timezone.now())
