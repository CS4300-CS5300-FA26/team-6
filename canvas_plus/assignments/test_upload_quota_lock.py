"""Simultaneous uploads cannot both take a student's last quota slot (PostgreSQL only)."""
# Django supplies managers dynamically; pytest resolves application imports.
# pylint: disable=no-member,import-error

import threading
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TransactionTestCase

from assignments import uploads
from assignments.models import Assignment, StudyFile
from assignments.test_models import make_user, use_temp_media_root

CANVAS_ASSIGNMENT = {
    "canvas_assignment_id": 101, "canvas_course_id": 42,
    "title": "Project", "course_name": "CS 4300", "due_date": None,
}


@pytest.mark.integration
@pytest.mark.skipif(connection.vendor != "postgresql",
                    reason="SQLite ignores row locks; CI runs this against PostgreSQL")
class UploadQuotaLockTests(TransactionTestCase):
    """Real concurrent transactions, so each upload thread uses its own connection."""

    def setUp(self):
        """A student one file short of the limit, with the assignment already synced."""
        use_temp_media_root(self)
        self.user = make_user("quota-lock-student")
        Assignment.objects.create(user=self.user, canvas_assignment_id=101,
                                  canvas_course_id=42, title="Project", course="CS 4300")
        StudyFile.objects.bulk_create([
            StudyFile(user=self.user, file=f"study_files/{self.user.pk}/existing-{index}.txt",
                      original_name=f"existing-{index}.txt", size=1)
            for index in range(uploads.MAX_USER_FILE_COUNT - 1)
        ])

    def test_postgres_lock_lets_one_of_two_simultaneous_uploads_take_the_last_slot(self):
        """Given two uploads at once for the last slot, one saves and the other is rejected."""
        real_check = uploads.check_quota
        both_checked = threading.Barrier(2)

        def check_then_wait(user, files):
            real_check(user, files)
            try:
                # Without the lock both uploads pass the check here before either saves.
                both_checked.wait(timeout=2)
            except threading.BrokenBarrierError:
                pass  # With the lock, the other upload is still waiting for it.

        outcomes = []

        def upload(name):
            try:
                uploads.save_attachments(self.user, CANVAS_ASSIGNMENT,
                                         [SimpleUploadedFile(name, b"x")])
                outcomes.append("saved")
            except ValidationError as error:
                outcomes.append(error.messages[0])
            finally:
                connection.close()

        with patch("assignments.uploads.check_quota", side_effect=check_then_wait):
            threads = [threading.Thread(target=upload, args=(f"last-{n}.txt",)) for n in (1, 2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(sorted(outcomes), [
            "Upload would exceed your 100-file limit. Remove some files and try again.",
            "saved",
        ])
        self.assertEqual(StudyFile.objects.filter(user=self.user).count(),
                         uploads.MAX_USER_FILE_COUNT)
