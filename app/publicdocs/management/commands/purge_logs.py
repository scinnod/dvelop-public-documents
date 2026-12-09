from django.core.management.base import BaseCommand

from publicdocs.logbook import purge_old_logs


class Command(BaseCommand):
    help = "Delete download log rows older than LOG_RETENTION_DAYS (also done automatically on regular requests)."

    def handle(self, *args, **options):
        deleted = purge_old_logs()
        self.stdout.write(f"Deleted {deleted} row(s).")
