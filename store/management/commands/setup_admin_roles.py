from django.core.management.base import BaseCommand

from store.access import ADMIN_ROLES, ensure_admin_groups


class Command(BaseCommand):
    help = "Create the SENKAIMON administrative groups and assign their permissions."

    def handle(self, *args, **options):
        ensure_admin_groups()
        self.stdout.write(self.style.SUCCESS(
            "Roles configurados: " + ", ".join(
                role["name"] for role in ADMIN_ROLES.values()
            )
        ))
