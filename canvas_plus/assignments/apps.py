"""Django application configuration for the assignments app."""

from django.apps import AppConfig


class AssignmentsConfig(AppConfig):
    """Configuration class for the assignments application."""

    name = 'assignments'

    def ready(self):
        """Register assignment model signal receivers."""
        from . import signals  # pylint: disable=import-outside-toplevel,unused-import
