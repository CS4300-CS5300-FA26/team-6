"""Tests for synchronizing searchable Canvas course content."""

import pytest

from django.contrib.auth import get_user_model

from courses.models import CourseContent
from courses.sync import sync_canvas_course_content


@pytest.mark.django_db
def test_sync_stores_all_course_content_types():
    """Modules, pages, and announcements should be indexed locally."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="content-sync-student",
    )

    # Define the Canvas course being synchronized.
    course = {
        "id": 42,
        "name": "CS 4300",
    }

    # Simulate the retrieved Canvas modules.
    modules = [
        {
            "id": 101,
            "name": "Week 5",
        },
    ]

    # Simulate the retrieved Canvas pages.
    pages = [
        {
            "page_id": 201,
            "url": "midterm-review",
            "title": "Midterm Review",
            "body": "<p>Review recursion before the exam.</p>",
        },
    ]

    # Simulate the retrieved Canvas announcements.
    announcements = [
        {
            "id": 301,
            "title": "Exam Reminder",
            "message": "<p>Bring your calculator.</p>",
            "html_url": (
                "https://canvas.example.edu/courses/42/"
                "discussion_topics/301"
            ),
        },
    ]

    # Synchronize all three content types into the local database.
    sync_canvas_course_content(
        user=user,
        course=course,
        modules=modules,
        pages=pages,
        announcements=announcements,
        base_url="https://canvas.example.edu",
    )

    # Confirm all three content types were stored.
    assert CourseContent.objects.filter(user=user).count() == 3

    # Verify the module was stored independently of its contents.
    module = CourseContent.objects.get(
        user=user,
        content_type="module",
    )

    assert module.title == "Week 5"
    assert module.body == ""
    assert module.canvas_url == (
        "https://canvas.example.edu/courses/42/modules#module_101"
    )

    # Verify the page contains searchable body text.
    page = CourseContent.objects.get(
        user=user,
        content_type="page",
    )

    assert page.title == "Midterm Review"
    assert page.body == "Review recursion before the exam."
    assert page.canvas_url == (
        "https://canvas.example.edu/courses/42/pages/midterm-review"
    )

    # Verify the announcement contains its searchable message.
    announcement = CourseContent.objects.get(
        user=user,
        content_type="announcement",
    )

    assert announcement.title == "Exam Reminder"
    assert announcement.body == "Bring your calculator."
    assert announcement.canvas_url == announcements[0]["html_url"]

    # Confirm every record belongs to the correct course.
    assert CourseContent.objects.filter(
        user=user,
        canvas_course_id=42,
        course="CS 4300",
    ).count() == 3


@pytest.mark.django_db
def test_sync_updates_content_without_creating_duplicates():
    """Repeated synchronization should update existing records."""

    # Create the student and course.
    user = get_user_model().objects.create_user(
        username="repeat-sync-student",
    )

    course = {
        "id": 42,
        "name": "CS 4300",
    }

    # Synchronize the original module.
    sync_canvas_course_content(
        user=user,
        course=course,
        modules=[
            {"id": 101, "name": "Week 5"},
        ],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Synchronize the same module with an updated name.
    sync_canvas_course_content(
        user=user,
        course=course,
        modules=[
            {"id": 101, "name": "Week 5 Revised"},
        ],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # The original record should be updated, not duplicated.
    assert CourseContent.objects.filter(user=user).count() == 1

    content = CourseContent.objects.get(user=user)

    assert content.title == "Week 5 Revised"