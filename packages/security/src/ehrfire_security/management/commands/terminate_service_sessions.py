from django.core.management.base import BaseCommand, CommandError
from ehrfire_security.sessions import terminate_sessions


class Command(BaseCommand):
    help = "Trusted operator command: terminate one account's sessions in this service only"

    def add_arguments(self, parser):
        parser.add_argument("--user-id", required=True)
        parser.add_argument("--reason", required=True, choices=["manual", "incident"])

    def handle(self, *args, **options):
        try:
            terminate_sessions(user_id=options["user_id"], reason=options["reason"])
        except Exception:
            raise CommandError("Session termination failed") from None
        self.stdout.write("Service session termination recorded")
