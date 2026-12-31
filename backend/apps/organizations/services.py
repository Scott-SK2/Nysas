"""Organisations, membres, équipes, invitations. Toute écriture métier de l'app passe par ce module."""

from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts import services as accounts
from apps.accounts.models import User
from apps.audit import services as audit
from apps.notifications import services as notifications
from common.errors import AlreadyTaken, Forbidden, InvitationExpired, NotFound, ValidationFailed

from . import access
from .models import (
    Contact,
    Invitation,
    Membership,
    MembershipCapability,
    Organization,
    Role,
    Team,
    TeamMember,
    Tenant,
)
from .signals import membership_revoked

# --- Tenants et organisations --------------------------------------------------------------------------------


@transaction.atomic
def create_tenant(owner: User, tenant_name: str, organization_name: str, organization_type="other"):
    """Ouverture d'un espace client. Réservé à l'exploitation (commande create_tenant), pas à l'API."""
    tenant = Tenant.objects.create(name=tenant_name, owner=owner)
    organization = Organization.objects.create(tenant=tenant, name=organization_name, type=organization_type)
    Membership.objects.create(organization=organization, user=owner, role=Role.OWNER)
    audit.record(None, "tenant.create", organization, changes={"tenant_id": str(tenant.pk)})
    return tenant, organization


def _owned_tenant(actor, tenant_id):
    tenant = Tenant.objects.select_for_update().filter(pk=tenant_id, owner=actor).first()
    if tenant is None:
        raise NotFound()
    if tenant.status != "active":
        raise Forbidden("Cet espace client est fermé.")
    return tenant


@transaction.atomic
def transfer_tenant(actor, tenant_id, membership_id):
    """Transfert de propriété (4.3) : le nouveau propriétaire est un administrateur actif de l'espace client.
    L'ancien propriétaire devient administrateur."""
    tenant = _owned_tenant(actor, tenant_id)
    target = (
        access.active_memberships_all()
        .filter(pk=membership_id, organization__tenant=tenant, role=Role.ORG_ADMIN)
        .select_related("user")
        .first()
    )
    if target is None:
        raise ValidationFailed(fields={"membership_id": ["Choisissez un administrateur actif de cet espace client."]})
    new_owner = target.user
    tenant.owner = new_owner
    tenant.save(update_fields=["owner", "updated_at"])
    for organization in Organization.objects.filter(tenant=tenant):
        Membership.objects.filter(organization=organization, user=actor, role=Role.OWNER).update(
            role=Role.ORG_ADMIN, updated_at=timezone.now()
        )
        Membership.objects.update_or_create(
            organization=organization, user=new_owner,
            defaults={"role": Role.OWNER, "status": Membership.Status.ACTIVE, "expires_at": None},
        )  # fmt: skip
        audit.record(actor, "tenant.transfer", organization, changes={"new_owner_id": str(new_owner.pk)})
    notifications.notify(new_owner, "tenant.transferred", dedup_key=f"tenant:{tenant.pk}:owner:{new_owner.pk}")
    return tenant


@transaction.atomic
def close_tenant(actor, tenant_id):
    """Fermeture : toutes les organisations passent en lecture seule. Rien n'est effacé."""
    tenant = _owned_tenant(actor, tenant_id)
    tenant.status = "closed"
    tenant.save(update_fields=["status", "updated_at"])
    for organization in Organization.objects.filter(tenant=tenant):
        if organization.status != Organization.Status.ARCHIVED:
            organization.status = Organization.Status.ARCHIVED
            organization.save(update_fields=["status", "updated_at"])
        audit.record(actor, "tenant.close", organization)
    return tenant


def _tenants_where_can_create(actor):
    owned = set(Tenant.objects.filter(owner=actor, status="active").values_list("pk", flat=True))
    delegated = set(
        access.active_memberships(actor)
        .filter(role=Role.ORG_ADMIN, capabilities__capability="org.create")
        .values_list("organization__tenant_id", flat=True)
    )
    return owned | delegated


def list_organizations(actor):
    return Organization.objects.filter(pk__in=access.organization_ids(actor)).order_by("name")


@transaction.atomic
def create_organization(actor, data: dict):
    allowed = _tenants_where_can_create(actor)
    tenant_id = data.get("tenant_id")
    if tenant_id is None:
        if len(allowed) != 1:
            if not allowed:
                raise Forbidden()
            raise ValidationFailed(fields={"tenant_id": ["Précisez l'espace client."]})
        tenant_id = next(iter(allowed))
    elif tenant_id not in allowed:
        # Tenant visible (l'acteur y a un membership) mais sans droit de création : 403. Sinon 404.
        if access.active_memberships(actor).filter(organization__tenant_id=tenant_id).exists():
            raise Forbidden()
        raise NotFound()
    tenant = Tenant.objects.get(pk=tenant_id)
    organization = Organization.objects.create(
        tenant=tenant,
        name=data["name"],
        type=data.get("type", Organization.Type.OTHER),
        timezone=data.get("timezone", "Europe/Brussels"),
        contact=data.get("contact", ""),
    )
    Membership.objects.create(organization=organization, user=tenant.owner, role=Role.OWNER)
    if actor.pk != tenant.owner_id:
        Membership.objects.create(organization=organization, user=actor, role=Role.ORG_ADMIN)
    audit.record(actor, "org.create", organization, organization_id=organization.pk)
    return organization


@transaction.atomic
def update_organization(actor, organization_id, data: dict):
    capability = "org.archive" if "status" in data else "org.update"
    membership = access.require_capability(actor, organization_id, capability, write=False)
    organization = Organization.objects.select_for_update().get(pk=membership.organization_id)
    changes = {}
    for field in ("name", "type", "timezone", "contact", "status", "assistant_max_autonomy_level"):
        if field in data and getattr(organization, field) != data[field]:
            changes[field] = [getattr(organization, field), data[field]]
            setattr(organization, field, data[field])
    if changes:
        if organization.tenant.status != "active":
            raise Forbidden("Cet espace client est fermé.")
        if organization.status == Organization.Status.ARCHIVED and "status" not in changes:
            raise Forbidden("Organisation archivée : lecture seule.")
        organization.save()
        action = "org.archive" if changes.get("status", [None, None])[1] == "archived" else "org.update"
        audit.record(actor, action, organization, organization_id=organization.pk, changes=changes)
    return organization


# --- Membres -------------------------------------------------------------------------------------------------


def list_members(actor, organization_id):
    membership = access.membership_for(actor, organization_id)
    return (
        access.visible_memberships(membership)
        .select_related("user")
        .prefetch_related("capabilities", "team_links")
        .order_by("user__full_name", "id")
    )


def _target_membership(actor, membership_id, capability):
    """Résout un membership cible : 404 s'il est hors périmètre de l'acteur, 403 si l'action est interdite."""
    target = Membership.objects.select_related("organization", "user").filter(pk=membership_id).first()
    if target is None:
        raise NotFound()
    mine = access.membership_for(actor, target.organization_id)
    if not access.visible_memberships(mine).filter(pk=target.pk).exists():
        raise NotFound()
    if not access.has_capability(mine, capability):
        raise Forbidden()
    access.ensure_writable(target.organization)
    return mine, target


def _check_can_manage_role(mine: Membership, role: str):
    """Qui peut attribuer ou retirer quel rôle : seul le propriétaire touche aux administrateurs ;
    un responsable d'équipe délégué ne gère que des collaborateurs et des prestataires."""
    if role == Role.OWNER:
        raise Forbidden("Le propriétaire ne change que par transfert de propriété.")
    if role == Role.ORG_ADMIN and mine.role != Role.OWNER:
        raise Forbidden()
    if mine.role == Role.TEAM_LEAD and role not in (Role.MEMBER, Role.EXTERNAL):
        raise Forbidden()


@transaction.atomic
def change_role(actor, membership_id, role: str):
    mine, target = _target_membership(actor, membership_id, "member.invite")
    _check_can_manage_role(mine, target.role)
    _check_can_manage_role(mine, role)
    if target.role == role:
        return target
    if role != Role.EXTERNAL and TeamMember.objects.filter(membership=target, team__is_partner=True).exists():
        raise ValidationFailed(fields={"role": ["Ce membre appartient à une équipe partenaire."]})
    old = target.role
    target.role = role
    target.save(update_fields=["role", "updated_at"])
    target.capabilities.exclude(capability__in=access.DELEGABLE[role]).delete()
    audit.record(actor, "member.role_change", target, changes={"role": [old, role]})
    return target


@transaction.atomic
def revoke_membership(actor, membership_id):
    mine, target = _target_membership(actor, membership_id, "member.revoke")
    _check_can_manage_role(mine, target.role)
    if target.status == Membership.Status.REVOKED:
        return target
    target.status = Membership.Status.REVOKED
    target.save(update_fields=["status", "updated_at"])
    audit.record(actor, "member.revoke", target)
    membership_revoked.send(sender=Membership, membership=target, actor=actor)
    return target


@transaction.atomic
def set_capabilities(actor, membership_id, capabilities: list[str]):
    mine, target = _target_membership(actor, membership_id, "member.invite")
    if not access.is_admin(mine):
        raise Forbidden()
    wanted = set(capabilities)
    invalid = wanted - access.DELEGABLE[target.role]
    if invalid:
        raise ValidationFailed(
            fields={"capabilities": [f"Non délégable au rôle {target.role} : {', '.join(sorted(invalid))}."]}
        )
    current = set(target.capabilities.values_list("capability", flat=True))
    if "org.create" in (wanted ^ current) and mine.role != Role.OWNER:
        raise Forbidden()
    target.capabilities.filter(capability__in=current - wanted).delete()
    MembershipCapability.objects.bulk_create(
        [MembershipCapability(membership=target, capability=c, granted_by=actor) for c in wanted - current]
    )
    if wanted != current:
        audit.record(actor, "member.capabilities", target, changes={"capabilities": [sorted(current), sorted(wanted)]})
    return target


# --- Invitations ---------------------------------------------------------------------------------------------


@transaction.atomic
def invite(actor, organization_id, email: str, role: str, team_id=None):
    mine = access.require_capability(actor, organization_id, "member.invite")
    _check_can_manage_role(mine, role)
    email = email.strip().lower()
    team = None
    if team_id:
        team = Team.objects.filter(pk=team_id, organization_id=organization_id).first()
        if team is None:
            raise ValidationFailed(fields={"team_id": ["Équipe inconnue."]})
        if team.is_partner and role != Role.EXTERNAL:
            raise ValidationFailed(fields={"role": ["Une équipe partenaire n'accueille que des prestataires."]})
        if mine.role == Role.TEAM_LEAD and team.pk not in set(access.team_ids(mine, lead_only=True)):
            raise Forbidden()
    elif mine.role == Role.TEAM_LEAD:
        raise ValidationFailed(fields={"team_id": ["Précisez l'une de vos équipes."]})
    if Membership.objects.filter(
        organization_id=organization_id, user__email__iexact=email, status=Membership.Status.ACTIVE
    ).exists():
        raise ValidationFailed(fields={"email": ["Cette personne est déjà membre."]})
    Invitation.objects.filter(organization_id=organization_id, email=email, status=Invitation.Status.PENDING).update(
        status=Invitation.Status.REVOKED
    )
    raw, hashed = accounts.new_token()
    days = settings.NYSAS["INVITATION_VALIDITY_DAYS"]
    invitation = Invitation.objects.create(
        organization_id=organization_id,
        email=email,
        role=role,
        team=team,
        token_hash=hashed,
        expires_at=timezone.now() + timedelta(days=days),
        invited_by=actor,
    )
    notifications.queue_email(
        to=email,
        template="invitation",
        context={
            "organization": mine.organization.name,
            "inviter": actor.full_name,
            "days": days,
            "url": f"{settings.WEB_ORIGIN}/invitations/{raw}",
        },
    )
    audit.record(actor, "member.invite", invitation, changes={"role": role})
    return invitation


def list_invitations(actor, organization_id):
    access.require_capability(actor, organization_id, "member.invite", write=False)
    return Invitation.objects.filter(organization_id=organization_id).order_by("-created_at")


@transaction.atomic
def revoke_invitation(actor, invitation_id):
    invitation = Invitation.objects.select_for_update().filter(pk=invitation_id).first()
    if invitation is None:
        raise NotFound()
    access.require_capability(actor, invitation.organization_id, "member.invite")
    if invitation.status != Invitation.Status.PENDING:
        raise ValidationFailed("Cette invitation n'est plus en attente.")
    invitation.status = Invitation.Status.REVOKED
    invitation.save(update_fields=["status", "updated_at"])
    audit.record(actor, "member.invitation_revoke", invitation)


@transaction.atomic
def accept_invitation(token: str, *, full_name=None, password=None):
    """Jeton à usage unique. Crée le compte si l'adresse est inconnue ; sinon le mot de passe du compte
    existant est exigé, pour qu'un lien intercepté ne suffise pas à rattacher ce compte."""
    invitation = (
        Invitation.objects.select_for_update()
        .select_related("organization")
        .filter(token_hash=accounts.hash_token(token))
        .first()
    )
    if invitation is None:
        raise NotFound()
    if invitation.status == Invitation.Status.ACCEPTED:
        raise AlreadyTaken("Cette invitation a déjà été utilisée.")
    if invitation.status != Invitation.Status.PENDING or invitation.expires_at <= timezone.now():
        raise InvitationExpired()
    user = User.objects.filter(email__iexact=invitation.email).first()
    if user is None:
        if not full_name or not password:
            raise ValidationFailed(fields={"full_name": ["Obligatoire."], "password": ["Obligatoire."]})
        user = accounts.create_user(invitation.email, full_name, password)
    elif not user.is_active or not password or not user.check_password(password):
        raise ValidationFailed(fields={"password": ["Mot de passe du compte existant requis."]})
    membership, created = Membership.objects.get_or_create(
        organization=invitation.organization, user=user, defaults={"role": invitation.role}
    )
    if not created:
        membership.role, membership.status, membership.expires_at = invitation.role, Membership.Status.ACTIVE, None
        membership.save()
        membership.capabilities.all().delete()
    if invitation.team_id:
        TeamMember.objects.get_or_create(team_id=invitation.team_id, membership=membership)
    invitation.status = Invitation.Status.ACCEPTED
    invitation.save(update_fields=["status", "updated_at"])
    audit.record(user, "member.join", membership, changes={"role": invitation.role})
    return membership


# --- Équipes -------------------------------------------------------------------------------------------------


def list_teams(actor, organization_id):
    mine = access.membership_for(actor, organization_id)
    qs = Team.objects.filter(organization_id=organization_id)
    if mine.role == Role.EXTERNAL:
        qs = qs.filter(pk__in=access.team_ids(mine))
    return qs.prefetch_related("members__membership__user").order_by("name")


def _require_team_manage(actor, team_id, *, create_in=None):
    if create_in is not None:
        mine = access.require_capability(actor, create_in, "team.manage")
        if not access.is_admin(mine):
            raise Forbidden()  # un responsable d'équipe gère ses équipes mais n'en crée pas
        return mine, None
    team = Team.objects.filter(pk=team_id).first()
    if team is None:
        raise NotFound()
    mine = access.membership_for(actor, team.organization_id)
    if mine.role == Role.EXTERNAL and team.pk not in set(access.team_ids(mine)):
        raise NotFound()
    if not access.has_capability(mine, "team.manage"):
        raise Forbidden()
    if not access.is_admin(mine) and team.pk not in set(access.team_ids(mine, lead_only=True)):
        raise Forbidden()
    access.ensure_writable(mine.organization)
    return mine, team


@transaction.atomic
def create_team(actor, organization_id, name: str, is_partner=False):
    _require_team_manage(actor, None, create_in=organization_id)
    try:
        with transaction.atomic():
            team = Team.objects.create(organization_id=organization_id, name=name.strip(), is_partner=is_partner)
    except IntegrityError:
        raise ValidationFailed(fields={"name": ["Une équipe porte déjà ce nom."]})
    audit.record(actor, "team.create", team)
    return team


@transaction.atomic
def update_team(actor, team_id, data: dict):
    mine, team = _require_team_manage(actor, team_id)
    if "is_partner" in data and data["is_partner"] != team.is_partner:
        if not access.is_admin(mine):
            raise Forbidden()
        if data["is_partner"] and team.members.exclude(membership__role=Role.EXTERNAL).exists():
            raise ValidationFailed(fields={"is_partner": ["L'équipe compte des membres internes."]})
        team.is_partner = data["is_partner"]
    if "name" in data:
        team.name = data["name"].strip()
    try:
        with transaction.atomic():
            team.save()
    except IntegrityError:
        raise ValidationFailed(fields={"name": ["Une équipe porte déjà ce nom."]})
    audit.record(actor, "team.update", team)
    return team


@transaction.atomic
def delete_team(actor, team_id):
    mine, team = _require_team_manage(actor, team_id)
    if not access.is_admin(mine):
        raise Forbidden()
    from apps.missions.services import team_has_open_assignments

    if team_has_open_assignments(team.pk):
        raise ValidationFailed("Cette équipe porte encore des missions ouvertes.")
    audit.record(actor, "team.delete", team)
    team.delete()


@transaction.atomic
def set_team_member(actor, team_id, membership_id, *, is_lead=False, skills=None):
    mine, team = _require_team_manage(actor, team_id)
    membership = Membership.objects.filter(
        pk=membership_id, organization_id=team.organization_id, status=Membership.Status.ACTIVE
    ).first()
    if membership is None:
        raise ValidationFailed(fields={"membership_id": ["Membre inconnu dans cette organisation."]})
    if team.is_partner and membership.role != Role.EXTERNAL:
        raise ValidationFailed(fields={"membership_id": ["Une équipe partenaire n'accueille que des prestataires."]})
    if is_lead and not access.is_admin(mine):
        existing = TeamMember.objects.filter(team=team, membership=membership).first()
        if existing is None or not existing.is_lead:
            raise Forbidden()  # seul un administrateur désigne un responsable d'équipe
    link, _ = TeamMember.objects.update_or_create(
        team=team, membership=membership, defaults={"is_lead": is_lead, "skills": skills or []}
    )
    audit.record(actor, "team.member_set", team, changes={"membership_id": str(membership.pk), "is_lead": is_lead})
    return link


@transaction.atomic
def remove_team_member(actor, team_id, membership_id):
    _, team = _require_team_manage(actor, team_id)
    deleted, _ = TeamMember.objects.filter(team=team, membership_id=membership_id).delete()
    if not deleted:
        raise NotFound()
    audit.record(actor, "team.member_remove", team, changes={"membership_id": str(membership_id)})


# --- Contacts ------------------------------------------------------------------------------------------------


def list_contacts(actor, organization_id):
    mine = access.membership_for(actor, organization_id)
    if mine.role == Role.EXTERNAL:
        raise Forbidden()
    return Contact.objects.filter(organization_id=organization_id).order_by("name", "id")


@transaction.atomic
def create_contact(actor, organization_id, data: dict):
    access.require_capability(actor, organization_id, "event.create")
    contact = Contact.objects.create(organization_id=organization_id, **data)
    audit.record(actor, "contact.create", contact)
    return contact
