"""Rôles et capacités (cahier, chapitre 4). Point d'entrée unique des contrôles de droits.

Le rôle est lu en base à chaque requête : une révocation prend effet à la requête suivante.
"""

from django.db.models import Q
from django.utils import timezone

from common.errors import Forbidden, NotFound

from .models import Membership, Organization, Role, TeamMember

# Capacités acquises par le rôle seul.
ROLE_CAPABILITIES = {
    Role.OWNER: {
        "org.create",
        "org.update",
        "org.archive",
        "member.invite",
        "member.revoke",
        "team.manage",
        "event.create",
        "mission.create",
        "mission.assign",
        "data.export",
        "audit.read",
    },
    Role.ORG_ADMIN: {
        "org.update",
        "org.archive",
        "member.invite",
        "member.revoke",
        "team.manage",
        "event.create",
        "mission.create",
        "mission.assign",
        "data.export",
        "audit.read",
    },
    # team.manage et mission.assign sont limités à ses équipes : le périmètre est vérifié par les services.
    Role.TEAM_LEAD: {"team.manage", "event.create", "mission.create", "mission.assign"},
    Role.MEMBER: set(),
    Role.EXTERNAL: set(),
}

# Capacités « déléguées » ou « si autorisé » : accordées explicitement (table membership_capability).
DELEGABLE = {
    Role.OWNER: set(),
    Role.ORG_ADMIN: {"org.create"},
    Role.TEAM_LEAD: {"member.invite", "member.revoke", "data.export"},
    Role.MEMBER: {"event.create", "mission.create"},
    Role.EXTERNAL: set(),
}

PRIVILEGED_ROLES = (Role.OWNER, Role.ORG_ADMIN)


def active_memberships(user):
    now = timezone.now()
    return Membership.objects.filter(user=user, status=Membership.Status.ACTIVE).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now)
    )


def active_memberships_all():
    now = timezone.now()
    return Membership.objects.filter(status=Membership.Status.ACTIVE).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now)
    )


def has_privileged_role(user) -> bool:
    return active_memberships(user).filter(role__in=PRIVILEGED_ROLES).exists()


def membership_for(user, organization_id) -> Membership:
    """Membership actif de l'acteur dans l'organisation, sinon 404 : l'organisation est hors périmètre."""
    membership = active_memberships(user).filter(organization_id=organization_id).select_related("organization").first()
    if membership is None:
        raise NotFound()
    return membership


def has_capability(membership: Membership, capability: str) -> bool:
    if capability in ROLE_CAPABILITIES[membership.role]:
        return True
    if capability in DELEGABLE[membership.role]:
        return membership.capabilities.filter(capability=capability).exists()
    return False


def ensure_writable(organization: Organization):
    if organization.status != Organization.Status.ACTIVE:
        raise Forbidden("Organisation archivée : lecture seule.")


def require_capability(user, organization_id, capability, *, write=True) -> Membership:
    membership = membership_for(user, organization_id)
    if not has_capability(membership, capability):
        raise Forbidden()
    if write:
        ensure_writable(membership.organization)
    return membership


def is_admin(membership: Membership) -> bool:
    return membership.role in PRIVILEGED_ROLES


def team_ids(membership: Membership, *, lead_only=False):
    links = TeamMember.objects.filter(membership=membership)
    if lead_only:
        links = links.filter(is_lead=True)
    return links.values_list("team_id", flat=True)


def visible_memberships(membership: Membership):
    """Annuaire visible par l'acteur. Un prestataire externe ne voit que lui-même et ses coéquipiers."""
    qs = Membership.objects.filter(organization_id=membership.organization_id)
    if membership.role == Role.EXTERNAL:
        qs = qs.filter(Q(pk=membership.pk) | Q(team_links__team_id__in=team_ids(membership))).distinct()
    if not is_admin(membership):
        qs = qs.filter(status=Membership.Status.ACTIVE)
    return qs


def organization_ids(user):
    return active_memberships(user).values_list("organization_id", flat=True)
