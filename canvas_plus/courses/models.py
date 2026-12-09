"""What Canvas+ keeps about a student's courses between visits."""
from django.conf import settings
from django.db import models


class CourseContent(models.Model):
    """Locally indexed Canvas content owned by an individual student."""

    # Define the supported searchable Canvas content types.
    class ContentType(models.TextChoices):
        """Available course content categories."""

        MODULE = "module", "Module"
        PAGE = "page", "Page"
        ANNOUNCEMENT = "announcement", "Announcement"

    # Associate each indexed record with its owning student.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="course_content",
    )

    # Store the Canvas identifiers used to identify each content item.
    canvas_course_id = models.PositiveBigIntegerField()
    canvas_content_id = models.PositiveBigIntegerField()

    # Store the course name for display in search results.
    course = models.CharField(max_length=200)

    # Identify the type of Canvas content represented by this record.
    content_type = models.CharField(
        max_length=20,
        choices=ContentType.choices,
    )

    # Store the searchable title or module name.
    title = models.CharField(max_length=255)

    # Store searchable page bodies and announcement messages.
    # Modules do not require body content.
    body = models.TextField(blank=True, default="")

    # Store the direct link to the original content in Canvas.
    canvas_url = models.URLField(max_length=500)

    class Meta:  # pylint: disable=too-few-public-methods  # Django Meta is config, not behavior
        """Prevent duplicate indexed content for the same student."""

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "user",
                    "canvas_course_id",
                    "content_type",
                    "canvas_content_id",
                ],
                name="unique_user_course_content",
            ),
        ]

    def __str__(self):
        """Return the content title for readable model representation."""
        return str(self.title)

class SavedSandbox(models.Model):
    """My Grade Simulator setup for one course, as I last saved it.

    setup has the session's shape: the version, Canvas's sandbox when I saved
    ("starting"), and my setup ("current").
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    course_id = models.PositiveBigIntegerField()  # Canvas's id for the course
    setup = models.JSONField()

    class Meta:  # pylint: disable=too-few-public-methods  # Django Meta is config, not behavior
        """One save per student per course; saving again replaces it."""

        constraints = [models.UniqueConstraint(fields=["user", "course_id"],
                                               name="one_saved_sandbox_per_course")]
