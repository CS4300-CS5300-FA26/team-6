"""Tests for the cleanup_orphaned_uploads management command."""
# Django supplies managers dynamically; pytest resolves application imports.
# pylint: disable=no-member,import-error

from datetime import timedelta
from io import StringIO
import os
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.utils import timezone

from assignments.models import StudyFile
from assignments.test_models import MediaRootTestCase, make_user, upload


def set_file_age(stored_name, age):
    """Backdate a locally stored file's mtime for grace-period tests."""
    target = Path(default_storage.path(stored_name))
    timestamp = (timezone.now() - age).timestamp()
    os.utime(target, (timestamp, timestamp))


@pytest.mark.integration
class CleanupOrphanedUploadsTests(MediaRootTestCase):
    """Only unreferenced files under study_files/ older than the grace period are removed."""

    def setUp(self):
        """Create one student owning test uploads in a temporary MEDIA_ROOT."""
        super().setUp()
        self.user = make_user("cleanup-student")

    def run_cleanup(self):
        """Invoke the management command and return its stdout text."""
        output = StringIO()
        call_command("cleanup_orphaned_uploads", stdout=output)
        return output.getvalue()

    def test_deletes_only_old_unreferenced_study_files(self):
        """Old orphans under study_files/ go; referenced, recent, and outside files stay."""
        referenced = upload(self.user, "referenced.pdf")
        set_file_age(referenced.file.name, timedelta(hours=3))

        old_orphan = default_storage.save(
            f"study_files/{self.user.pk}/old-orphan.txt", ContentFile(b"stale")
        )
        set_file_age(old_orphan, timedelta(hours=2))

        recent_orphan = default_storage.save(
            f"study_files/{self.user.pk}/recent-orphan.txt", ContentFile(b"in-flight")
        )
        set_file_age(recent_orphan, timedelta(minutes=10))

        outside_file = default_storage.save(
            "other_uploads/old-outside.txt", ContentFile(b"keep me")
        )
        set_file_age(outside_file, timedelta(hours=5))

        output = self.run_cleanup()

        self.assertEqual(output.strip(), "Removed 1 orphaned upload(s).")
        self.assertFalse(default_storage.exists(old_orphan))
        self.assertTrue(default_storage.exists(referenced.file.name))
        self.assertTrue(default_storage.exists(recent_orphan))
        self.assertTrue(default_storage.exists(outside_file))
        self.assertTrue(StudyFile.objects.filter(pk=referenced.pk).exists())

    def test_empty_storage_without_study_files_dir_succeeds_cleanly(self):
        """Running before any upload has created study_files/ removes zero objects."""
        output = self.run_cleanup()
        self.assertEqual(output.strip(), "Removed 0 orphaned upload(s).")
