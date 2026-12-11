import json

from django.core.management.base import BaseCommand

from notifications import scheduler


class Command(BaseCommand):
    help = ("Send the time-based notifications (countdown, daily brief, evening summary, dues, "
            "birthdays, ...). Run it every 30-60 minutes; it never sends the same message twice.")

    def handle(self, *args, **options):
        result = scheduler.run()
        self.stdout.write(json.dumps(result, indent=2, default=str))
