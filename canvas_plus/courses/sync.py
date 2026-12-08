"""Synchronization services for locally indexed Canvas course content."""

from html import unescape
from urllib.parse import quote

from django.db import transaction
from django.utils.html import strip_tags
from django.views.decorators.debug import sensitive_variables
from django.core.cache import cache

from accounts.canvas_client import (
    CanvasAPIError,
    CanvasAuthenticationError,
    canvas_base_url,
    list_course_modules,
    list_course_pages,
    list_course_announcements,
)

from .models import CourseContent

# Cache successful content indexing for one hour.
COURSE_CONTENT_CACHE_SECONDS = 60 * 60

def _plain_text(value):
    """Convert Canvas HTML content into searchable plain text."""

    # Handle modules and content without a body.
    if not value:
        return ""

    # Remove HTML tags and decode HTML entities.
    return unescape(strip_tags(value)).strip()


def _store_content(
    *,
    user,
    course,
    content_type,
    content_id,
    title,
    body,
    canvas_url,
):
    """Create or update an individual indexed content record."""

    # Identify records using their owner, course, type, and Canvas ID.
    # Update existing records instead of creating duplicates.
    CourseContent.objects.update_or_create(
        user=user,
        canvas_course_id=course["id"],
        canvas_content_id=content_id,
        content_type=content_type,
        defaults={
            "course": course["name"],
            "title": title,
            "body": _plain_text(body),
            "canvas_url": canvas_url,
        },
    )

def _remove_stale_content(
    user,
    course_id,
    content_type,
    returned_ids,
):
    """Remove indexed content no longer returned by Canvas."""

    # Restrict reconciliation to the current student,
    # course, and content type.
    records = CourseContent.objects.filter(
        user=user,
        canvas_course_id=course_id,
        content_type=content_type,
    )

    # Preserve content that Canvas successfully returned.
    if returned_ids:
        records = records.exclude(
            canvas_content_id__in=returned_ids,
        )

    # Remove stale records from the local search index.
    records.delete()

@transaction.atomic
def sync_canvas_course_content(
    *,
    user,
    course,
    modules,
    pages,
    announcements,
    base_url,
):
    """Store searchable Canvas content for an individual student."""

    # Normalize the Canvas base URL and construct the course URL.
    base_url = base_url.rstrip("/")
    course_url = f"{base_url}/courses/{course['id']}"

    # Index modules using only their names.
    # Nested module content is indexed separately when applicable.
    for module in modules:
        _store_content(
            user=user,
            course=course,
            content_type=CourseContent.ContentType.MODULE,
            content_id=module["id"],
            title=module["name"],
            body="",
            canvas_url=(
                f"{course_url}/modules#module_{module['id']}"
            ),
        )

    # Index pages using their titles and body content.
    for page in pages:
        # Encode the page slug so it remains a single URL path segment.
        page_slug = quote(page["url"], safe="")

        _store_content(
            user=user,
            course=course,
            content_type=CourseContent.ContentType.PAGE,
            content_id=page["page_id"],
            title=page["title"],
            body=page.get("body"),
            canvas_url=f"{course_url}/pages/{page_slug}",
        )

    # Index announcements using their titles and message content.
    for announcement in announcements:
        _store_content(
            user=user,
            course=course,
            content_type=CourseContent.ContentType.ANNOUNCEMENT,
            content_id=announcement["id"],
            title=announcement["title"],
            body=announcement.get("message"),
            canvas_url=announcement["html_url"],
        )

    # Remove modules no longer returned by Canvas.
    _remove_stale_content(
        user=user,
        course_id=course["id"],
        content_type=CourseContent.ContentType.MODULE,
        returned_ids={module["id"] for module in modules},
    )

    # Remove pages no longer returned by Canvas.
    _remove_stale_content(
        user=user,
        course_id=course["id"],
        content_type=CourseContent.ContentType.PAGE,
        returned_ids={page["page_id"] for page in pages},
    )

    # Remove announcements no longer returned by Canvas.
    _remove_stale_content(
        user=user,
        course_id=course["id"],
        content_type=CourseContent.ContentType.ANNOUNCEMENT,
        returned_ids={
            announcement["id"]
            for announcement in announcements
        },
    )

@sensitive_variables("token")
def index_canvas_course_content(
    user,
    token,
    courses,
    session=None,
):
    """Index active Canvas courses and return failed course IDs."""

    # Retrieve the configured and validated Canvas base URL.
    base_url = canvas_base_url()

    # Track courses that could not be successfully indexed.
    failed_courses = []

    # Process each active course independently.
    for course in courses:
        course_id = course["id"]

        try:
            # Retrieve all searchable content for the current course.
            modules = list_course_modules(
                token,
                course_id,
                session=session,
            )

            pages = list_course_pages(
                token,
                course_id,
                session=session,
            )

            announcements = list_course_announcements(
                token,
                course_id,
                session=session,
            )

        except CanvasAuthenticationError:
            # Authentication failures must reach the existing
            # expired-connection handler.
            raise

        except CanvasAPIError:
            # Preserve previously indexed content for this course
            # and continue indexing the remaining courses.
            failed_courses.append(course_id)
            continue

        # Synchronize only after all three API requests succeed.
        # Unexpected database errors must still propagate.
        sync_canvas_course_content(
            user=user,
            course=course,
            modules=modules,
            pages=pages,
            announcements=announcements,
            base_url=base_url,
        )

    # Identify courses currently returned by Canvas.
    active_course_ids = {course["id"] for course in courses}

    # Restrict inactive-course cleanup to the current student.
    inactive_content = CourseContent.objects.filter(user=user)

    # Preserve all active courses, including those whose content
    # retrieval failed during this indexing run.
    if active_course_ids:
        inactive_content = inactive_content.exclude(
            canvas_course_id__in=active_course_ids,
        )

    # Remove content belonging to courses no longer active.
    inactive_content.delete()

    # Return failed course IDs for caching and user feedback.
    return failed_courses

@sensitive_variables("token")
def index_canvas_course_content_if_needed(
    user,
    token,
    courses,
    connection,
    session=None,
):
    """Index course content and preserve failed course information."""

    # Use a versioned cache key because the cached value format
    # now stores failed course IDs instead of a success string.
    cache_key = (
        f"canvas-course-content-index:v2:{connection.pk}:"
        f"{connection.updated_at.timestamp()}"
    )

    # Retrieve the result of a previously completed indexing run.
    cached_failures = cache.get(cache_key)

    # An empty list represents a fully successful indexing run.
    # None represents a missing or expired cache entry.
    if cached_failures is not None:
        return False, cached_failures

    # Index active courses and collect ordinary per-course failures.
    # Authentication and unexpected errors still propagate.
    failed_courses = index_canvas_course_content(
        user=user,
        token=token,
        courses=courses,
        session=session,
    )

    # Cache completed indexing runs, including partial successes.
    # Exceptions prevent execution from reaching this cache write.
    cache.set(
        cache_key,
        failed_courses,
        COURSE_CONTENT_CACHE_SECONDS,
    )

    # Report that indexing occurred and identify failed courses.
    return True, failed_courses
