"""Migration tests for case-insensitive unique usernames on auth_user (#177)."""

# Django wires managers (objects) at runtime; this project lints without
# pylint-django, so pylint cannot infer those members.
# pylint: disable=no-member

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

PRIOR_MIGRATION = ("accounts", "0001_initial")
UNIQUE_USERNAME_MIGRATION = ("accounts", "0002_unique_lower_username")


@pytest.mark.integration
class UniqueLowerUsernameMigrationTests(TransactionTestCase):
    """The migration adds and removes a case-insensitive unique index on auth_user.username."""

    def setUp(self):
        self._migrate_to(PRIOR_MIGRATION)
        super().setUp()

    def tearDown(self):
        get_user_model().objects.all().delete()
        self._restore_schema()
        super().tearDown()

    def _executor(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        return executor

    def _migrate_to(self, target):
        executor = self._executor()
        executor.migrate([target])

    def _restore_schema(self):
        executor = self._executor()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_forward_and_reverse_migration_enforces_and_removes_index(self):
        """Applying 0002 rejects case-variant duplicates; rolling back to 0001 drops the index."""
        user_model = get_user_model()
        self._migrate_to(UNIQUE_USERNAME_MIGRATION)

        user_model.objects.create_user(username="Alice")
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                user_model.objects.create_user(username="alice")

        # Rolling back removes the unique index.
        self._migrate_to(PRIOR_MIGRATION)
        user_model.objects.create_user(username="alice")
        self.assertEqual(user_model.objects.filter(username__iexact="alice").count(), 2)

    def test_migration_aborts_with_conflict_details_when_case_variants_exist(self):
        """Existing case-variant usernames abort 0002 with a clear message and stay intact."""
        user_model = get_user_model()
        user_model.objects.create_user(username="steve")
        user_model.objects.create_user(username="stEve")

        with self.assertRaises(RuntimeError) as raised:
            self._migrate_to(UNIQUE_USERNAME_MIGRATION)

        message = str(raised.exception)
        self.assertIn("steve", message)
        self.assertIn("stEve", message)
        self.assertIn("rename or delete", message.lower())
        self.assertEqual(
            set(user_model.objects.values_list("username", flat=True)),
            {"steve", "stEve"},
        )
