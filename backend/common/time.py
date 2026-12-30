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


DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre"]  # fmt: skip


def spell_date(moment: datetime, tz_name: str) -> str:
    """« jeudi 20 mai 2027 » : les dates relatives sont toujours réaffichées en toutes lettres (8.6)."""
    local = moment.astimezone(ZoneInfo(tz_name))
    day = "1er" if local.day == 1 else str(local.day)
    return f"{DAYS[local.weekday()]} {day} {MONTHS[local.month - 1]} {local.year}"


def spell_time(moment: datetime, tz_name: str) -> str:
    local = moment.astimezone(ZoneInfo(tz_name))
    return f"{local.hour}h{local.minute:02d}" if local.minute else f"{local.hour}h"


def spell_moment(moment: datetime, tz_name: str) -> str:
    return f"{spell_date(moment, tz_name)} à {spell_time(moment, tz_name)}"


def spell_range(start: datetime, end: datetime, tz_name: str) -> str:
    tz = ZoneInfo(tz_name)
    if start.astimezone(tz).date() == end.astimezone(tz).date():
        return f"{spell_date(start, tz_name)}, de {spell_time(start, tz_name)} à {spell_time(end, tz_name)}"
    return f"du {spell_moment(start, tz_name)} au {spell_moment(end, tz_name)}"
