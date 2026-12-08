"""Delete confirmed orphaned uploads under study_files/ in default storage."""
from datetime import timedelta, timezone as dt_timezone

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.utils import timezone

from assignments.models import StudyFile

STUDY_FILES_PREFIX = "study_files"
ORPHAN_GRACE_PERIOD = timedelta(hours=1)


def _iter_stored_files(storage, prefix):
    """Yield stored object names under prefix using only Storage.listdir."""
    try:
        directories, files = storage.listdir(prefix)
    except FileNotFoundError:
        return
    for filename in files:
        if filename:
            yield f"{prefix}/{filename}"
    for directory in directories:
        if directory:
            yield from _iter_stored_files(storage, f"{prefix}/{directory}")


class Command(BaseCommand):
    """Remove stored objects under study_files/ that have no StudyFile row and are past grace."""

    help = "Delete orphaned study file objects in default storage older than 1 hour."

    def handle(self, *args, **options):
        """Walk study_files/ and delete confirmed orphans older than ORPHAN_GRACE_PERIOD."""
        # Django supplies model managers dynamically.
        referenced = set(
            StudyFile.objects.exclude(file="").values_list("file", flat=True)  # pylint: disable=no-member
        )
        cutoff = timezone.now() - ORPHAN_GRACE_PERIOD
        removed = 0
        for name in _iter_stored_files(default_storage, STUDY_FILES_PREFIX):
            if name in referenced:
                continue
            try:
                modified_at = default_storage.get_modified_time(name)
            except FileNotFoundError:
                continue
            if timezone.is_naive(modified_at):
                modified_at = timezone.make_aware(modified_at, dt_timezone.utc)
            if modified_at < cutoff:
                default_storage.delete(name)
                removed += 1
        self.stdout.write(f"Removed {removed} orphaned upload(s).")
