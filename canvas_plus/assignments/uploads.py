"""Validating, saving, and cleaning up student file attachments."""
import logging

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Sum
from django.db.models.functions import Coalesce

from .models import Assignment, Attachment, StudyFile

logger = logging.getLogger(__name__)

# Binary 25 MiB (26,214,400 bytes), so no student is rejected for a batch their
# OS shows as 25 MB or less. macOS Finder uses decimal units and may therefore
# show an accepted file as up to 26.2 MB, which is accepted deliberately.
MAX_UPLOAD_BATCH_BYTES = 25 * 1024 * 1024
MAX_USER_STORAGE_BYTES = 250 * 1024 * 1024
MAX_USER_FILE_COUNT = 100


def validate_batch(user, files):
    """Reject an empty batch, one over 25 MiB, or one exceeding the student's quotas."""
    if not files:
        raise ValidationError("Choose at least one file to upload.")
    if sum(item.size for item in files) > MAX_UPLOAD_BATCH_BYTES:
        raise ValidationError("File batch exceeds 25 MB limit")
    # Fast rejection before any Canvas request; save_attachments re-checks under a lock.
    check_quota(user, files)


def check_quota(user, files):
    """Reject a batch that would push the student past their storage or file-count limit."""
    # Django supplies model managers dynamically.
    usage = StudyFile.objects.filter(user=user).aggregate(  # pylint: disable=no-member
        total_bytes=Coalesce(Sum("size"), 0),
        file_count=Count("id"),
    )
    if usage["file_count"] + len(files) > MAX_USER_FILE_COUNT:
        raise ValidationError(
            "Upload would exceed your 100-file limit. Remove some files and try again."
        )
    if usage["total_bytes"] + sum(item.size for item in files) > MAX_USER_STORAGE_BYTES:
        raise ValidationError(
            "Upload would exceed your 250 MB storage limit. Remove some files and try again."
        )


def save_attachments(user, canvas_assignment, files):
    """Save a batch atomically, removing its stored bytes if any write fails.

    Raises ValidationError, with nothing saved, if the batch would exceed the
    student's quota once concurrent uploads have committed.
    """
    # Django supplies model managers and bound file methods dynamically.
    # pylint: disable=no-member
    stored_files = []
    try:
        with transaction.atomic():
            # Lock the student's row so their concurrent uploads check the quota one at a time.
            get_user_model().objects.select_for_update().get(pk=user.pk)
            check_quota(user, files)
            assignment, _ = Assignment.objects.get_or_create(
                user=user,
                canvas_assignment_id=canvas_assignment["canvas_assignment_id"],
                defaults={
                    "canvas_course_id": canvas_assignment["canvas_course_id"],
                    "title": canvas_assignment["title"][:200],
                    "course": canvas_assignment["course_name"][:100],
                    "due_date": canvas_assignment["due_date"],
                },
            )
            for content in files:
                study_file = StudyFile(
                    user=user, original_name=content.name[:255], size=content.size,
                )
                study_file.file.save(content.name, content, save=False)
                stored_files.append((study_file.file.storage, study_file.file.name))
                study_file.save()
                Attachment.objects.create(
                    user=user, assignment=assignment, study_file=study_file, category="",
                )
    except ValidationError:
        raise
    # Production S3 storage raises botocore errors beyond OSError.
    except Exception:  # pylint: disable=broad-exception-caught
        logger.exception("Unable to save attachment batch")
        for storage, name in stored_files:
            try:
                storage.delete(name)
            # Cleanup must preserve the original failure and try every stored file.
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception("Unable to remove stored file from failed attachment batch")
        raise


def remove_attachment(attachment):
    """Unlink an attachment, deleting its StudyFile if no other link references it."""
    # Django supplies model managers dynamically.
    # pylint: disable=no-member
    with transaction.atomic():
        study_file = StudyFile.objects.select_for_update().filter(
            pk=attachment.study_file_id,
        ).first()
        if study_file is None:
            # A simultaneous Remove of the same attachment already deleted the file.
            return
        attachment.delete()
        if not Attachment.objects.filter(study_file_id=study_file.pk).exists():
            study_file.delete()
