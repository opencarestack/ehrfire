"""Read-only static capability-stage report; no patient or configuration content."""

import json

from django.core.management.base import BaseCommand
from ehrfire_fhir_r5.catalog import support_matrix


class Command(BaseCommand):
    help = "Print experimental resource stages; never reads chart data or grants access."

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(support_matrix(), sort_keys=True))
