from common.context import get_correlation_id

from .models import AuditLog


def record(actor, action, obj=None, *, organization_id=None, changes=None, via="ui", object_type=None, object_id=None):
    """Journalise une écriture métier. `actor` vaut None pour une action du système."""
    if obj is not None:
        object_type = object_type or obj._meta.db_table
        object_id = object_id or obj.pk
        if organization_id is None:
            organization_id = getattr(obj, "organization_id", None)
    return AuditLog.objects.create(
        actor=actor,
        via="system" if actor is None else via,
        organization_id=organization_id,
        action=action,
        object_type=object_type or "",
        object_id=object_id,
        changes=changes or {},
        correlation_id=get_correlation_id(),
    )


def history(object_type, object_id):
    return (
        AuditLog.objects.filter(object_type=object_type, object_id=object_id)
        .select_related("actor")
        .order_by("created_at", "id")
    )


def organization_log(actor, organization_id):
    from apps.organizations import access

    access.require_capability(actor, organization_id, "audit.read", write=False)
    return AuditLog.objects.filter(organization_id=organization_id).select_related("actor")
