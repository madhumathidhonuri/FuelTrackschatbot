from django.core.management.base import BaseCommand
from bot.proactive_service import run_proactive_outreach


class Command(BaseCommand):
    help = "Run proactive WhatsApp license renewal reminders."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview proactive messages without sending via Meta.",
        )

    def handle(self, *args, **options):
        res = run_proactive_outreach(dry_run=bool(options.get("dry_run")))
        self.stdout.write(
            self.style.SUCCESS(
                f"Proactive outreach complete (dry_run={res['dry_run']}): "
                f"checked={res['checked']}, sent={res['sent']}, skipped={res['skipped']}"
            )
        )
