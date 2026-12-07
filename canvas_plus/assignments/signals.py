"""Signal handlers for cleaning up stored study files after deletion commits."""
from functools import partial
import logging

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import StudyFile

logger = logging.getLogger(__name__)


def _delete_stored_object(storage, name):
    """Best-effort deletion of a stored upload after its DB transaction commits."""
    try:
        storage.delete(name)
    # Storage backends raise provider-specific errors beyond OSError.
    except Exception:  # pylint: disable=broad-exception-caught
        logger.exception("Unable to delete stored file %s", name)


@receiver(post_delete, sender=StudyFile, dispatch_uid="assignments.delete_study_file_object")
def delete_study_file_on_commit(sender, instance, **kwargs):  # pylint: disable=unused-argument
    """Schedule stored object deletion once the StudyFile deletion commits."""
    if instance.file and instance.file.name:
        storage = instance.file.storage
        stored_name = instance.file.name
        transaction.on_commit(partial(_delete_stored_object, storage, stored_name))
