"""Django application configuration for the assignments app."""

from django.apps import AppConfig


class AssignmentsConfig(AppConfig):
    """Configuration class for the assignments application."""

    name = 'assignments'

    def ready(self):
        """Register assignment model signal receivers."""
        # Receivers can only be imported once models are loaded (Django signals docs).
        # pylint: disable-next=import-outside-toplevel,unused-import  # import registers receivers
        from . import signals
