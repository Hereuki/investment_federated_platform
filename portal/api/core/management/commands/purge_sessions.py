"""python manage.py purge_sessions   (docs/contracts/api/portal.md, 13): deletes web sessions past
their limits (8 hours after sign-in, or idle longer than SESSION_IDLE_SECONDS). Exit code 0."""

from django.core.management.base import BaseCommand

from ifp_common.logging import log_event


class Command(BaseCommand):
    help = "Deletes web sessions past their limits."

    def handle(self, *args, **options):
        from accounts.sessions import purge_expired

        log_event("sessions_purged", deleted=purge_expired())
