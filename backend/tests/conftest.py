import itertools
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.organizations import services as orgs
from apps.organizations.models import Membership, Team, TeamMember

_counter = itertools.count(1)


def make_user(name="User", **extra):
    n = next(_counter)
    extra.setdefault("mfa_enabled", True)
    return User.objects.create_user(email=f"{name.lower()}{n}@example.test", full_name=name, **extra)


def add_member(organization, role, name=None, **extra):
    user = make_user(name or role.title())
    return Membership.objects.create(organization=organization, user=user, role=role, **extra)


def api(user=None):
    client = APIClient()
    if user is not None:
        client.force_authenticate(user)
    return client


def idem():
    return {"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())}


def at(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()


class World:
    """Jeu de données fictif du cas pilote : un client, son équipe partenaire « Genius Harmony », et un
    second tenant sans rapport pour les tests d'isolation."""

    def __init__(self):
        self.owner = make_user("Dirigeant")
        self.tenant, self.org = orgs.create_tenant(self.owner, "Client SA", "Client SA", "company")
        self.owner_m = Membership.objects.get(organization=self.org, user=self.owner)
        self.admin_m = add_member(self.org, "org_admin", "Admin")
        self.lead_m = add_member(self.org, "team_lead", "Chef")
        self.member_m = add_member(self.org, "member", "Collab")
        self.member2_m = add_member(self.org, "member", "Collab2")
        # Équipe interne
        self.team = Team.objects.create(organization=self.org, name="Communication")
        TeamMember.objects.create(team=self.team, membership=self.lead_m, is_lead=True)
        TeamMember.objects.create(team=self.team, membership=self.member_m)
        TeamMember.objects.create(team=self.team, membership=self.member2_m)
        # Équipe partenaire
        self.scott_m = add_member(self.org, "external", "Scott")
        self.cadreur_m = add_member(self.org, "external", "Cadreur")
        self.partner = Team.objects.create(organization=self.org, name="Genius Harmony", is_partner=True)
        TeamMember.objects.create(team=self.partner, membership=self.scott_m, is_lead=True)
        TeamMember.objects.create(team=self.partner, membership=self.cadreur_m)
        # Prestataire sans aucune affectation
        self.outsider_ext_m = add_member(self.org, "external", "AutrePresta")
        # Autre organisation du même tenant, autre tenant
        self.other_org = orgs.create_organization(self.owner, {"name": "Filiale"})
        self.other_org_member_m = add_member(self.other_org, "org_admin", "AdminFiliale")
        self.stranger = make_user("Etranger")
        self.other_tenant, self.foreign_org = orgs.create_tenant(self.stranger, "Autre", "Autre SA")

    @property
    def scott(self):
        return self.scott_m.user


@pytest.fixture
def world(db):
    return World()


@pytest.fixture
def now():
    from django.utils import timezone

    return timezone.now()


def future(days=30, hours=0):
    from django.utils import timezone

    return timezone.now().replace(microsecond=0) + timedelta(days=days, hours=hours)
