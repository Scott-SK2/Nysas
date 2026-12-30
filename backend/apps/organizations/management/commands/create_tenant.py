import getpass

from django.core.management.base import BaseCommand, CommandError

from apps.accounts import services as accounts
from apps.accounts.models import User
from apps.organizations import services


class Command(BaseCommand):
    help = "Ouvre un espace client : tenant, première organisation et compte du dirigeant."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--full-name", required=True)
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--organization", required=True)
        parser.add_argument("--type", default="other")
        parser.add_argument("--password", help="À éviter hors développement : préférer la saisie interactive.")

    def handle(self, *args, **options):
        user = User.objects.filter(email__iexact=options["email"]).first()
        if user is None:
            password = options["password"] or getpass.getpass("Mot de passe du dirigeant : ")
            try:
                user = accounts.create_user(options["email"], options["full_name"], password)
            except Exception as exc:
                raise CommandError(getattr(exc, "fields", exc))
        tenant, organization = services.create_tenant(user, options["tenant"], options["organization"], options["type"])
        self.stdout.write(self.style.SUCCESS(f"Tenant {tenant.pk}, organisation {organization.pk}"))
