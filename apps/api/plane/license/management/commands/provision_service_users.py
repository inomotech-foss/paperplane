# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.core.management.base import BaseCommand, CommandError

from plane.license.utils.service_users import ServiceUserError, provision_service_users


class Command(BaseCommand):
    help = "Reconcile the chart-declared service users, their memberships and their API tokens"

    def handle(self, *args, **options):
        try:
            results = provision_service_users()
        except ServiceUserError as e:
            raise CommandError(str(e))

        for name, changes in results.items():
            if changes:
                self.stdout.write(self.style.SUCCESS(f"Service user {name}: updated {', '.join(changes)}."))
            else:
                self.stdout.write(f"Service user {name}: up to date.")
