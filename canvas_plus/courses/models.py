"""What Canvas+ keeps about a student's courses between visits."""
from django.conf import settings
from django.db import models


class SavedSandbox(models.Model):
    """My Grade Simulator setup for one course, as I last saved it.

    setup has the session's shape: the version, Canvas's sandbox when I saved
    ("starting"), and my setup ("current").
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    course_id = models.PositiveBigIntegerField()  # Canvas's id for the course
    setup = models.JSONField()

    class Meta:  # pylint: disable=too-few-public-methods
        """One save per student per course; saving again replaces it."""

        constraints = [models.UniqueConstraint(fields=["user", "course_id"],
                                               name="one_saved_sandbox_per_course")]
