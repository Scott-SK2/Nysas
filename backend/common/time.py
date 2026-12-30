"""Calculs de temps. Les instants sont stockés en UTC ; les règles « heure locale » passent par le fuseau IANA."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, available_timezones

from django.core.exceptions import ValidationError


def validate_timezone(value: str) -> None:
    if value not in available_timezones():
        raise ValidationError("Fuseau horaire IANA inconnu.")


def day_before_at(start_at: datetime, tz_name: str, at: time) -> datetime:
    """« La veille à 18h » : calculé en heure locale puis converti, pour rester juste au changement d'heure."""
    tz = ZoneInfo(tz_name)
    local_day = start_at.astimezone(tz).date() - timedelta(days=1)
    return datetime.combine(local_day, at, tzinfo=tz).astimezone(ZoneInfo("UTC"))


def overlaps(start_a, end_a, start_b, end_b) -> bool:
    """Deux créneaux qui se suivent ne sont pas en conflit."""
    return start_a < end_b and end_a > start_b
