from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.organizations import services
from apps.organizations.models import Membership, Team, TeamMember


class Command(BaseCommand):
    help = "Jeu de données fictif du cas pilote : un client, ses collaborateurs et l'équipe partenaire."

    def add_arguments(self, parser):
        parser.add_argument("--password", required=True, help="Mot de passe commun des comptes de démonstration.")

    @transaction.atomic
    def handle(self, *args, **options):
        if settings.APP_ENV not in ("local", "test"):
            raise CommandError("Données fictives : réservé aux environnements local et test.")
        if User.objects.filter(email="dirigeant@demo.test").exists():
            raise CommandError("Le jeu de données existe déjà.")

        def user(email, name):
            # Comptes sans MFA : en local, poser MFA_ENFORCED=false pour parcourir l'API sans enrôlement.
            return User.objects.create_user(
                email=email, full_name=name, password=options["password"], mfa_enabled=False
            )

        owner = user("dirigeant@demo.test", "Dominique Dirigeant")
        _, org = services.create_tenant(owner, "Client Démo", "Client Démo SA", "company")

        def member(email, name, role):
            return Membership.objects.create(organization=org, user=user(email, name), role=role)

        member("admin@demo.test", "Alex Admin", "org_admin")
        lead = member("chef@demo.test", "Camille Chef", "team_lead")
        collab = member("collab@demo.test", "Charlie Collab", "member")
        scott = member("scott@demo.test", "Scott (Genius Harmony)", "external")
        cadreur = member("cadreur@demo.test", "Sam Cadreur", "external")
        team = Team.objects.create(organization=org, name="Communication")
        TeamMember.objects.create(team=team, membership=lead, is_lead=True)
        TeamMember.objects.create(team=team, membership=collab)
        partner = Team.objects.create(organization=org, name="Genius Harmony", is_partner=True)
        TeamMember.objects.create(team=partner, membership=scott, is_lead=True, skills=["captation", "montage"])
        TeamMember.objects.create(team=partner, membership=cadreur, skills=["cadrage"])
        self.stdout.write(self.style.SUCCESS(f"Organisation {org.pk} créée, 6 comptes @demo.test."))
