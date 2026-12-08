"""Tests for locally indexed Canvas course content."""

import pytest

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from courses.models import CourseContent


@pytest.mark.django_db
def test_course_content_can_be_saved():
    """Canvas course content should be persisted locally."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="course-content-student",
    )

    # Store a Canvas page containing searchable information.
    content = CourseContent.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_content_id=201,
        course="CS 4300",
        content_type="page",
        title="Midterm Review",
        body="Review recursion before the exam.",
        canvas_url=(
            "https://canvas.example.edu/courses/42/pages/midterm-review"
        ),
    )

    # Reload the record to verify actual database persistence.
    content.refresh_from_db()

    assert content.user == user
    assert content.canvas_course_id == 42
    assert content.canvas_content_id == 201
    assert content.course == "CS 4300"
    assert content.content_type == "page"
    assert content.title == "Midterm Review"
    assert content.body == "Review recursion before the exam."


@pytest.mark.django_db
def test_duplicate_course_content_is_rejected():
    """The same content must not be indexed twice for one student."""

    # Create the student who owns the content.
    user = get_user_model().objects.create_user(
        username="duplicate-content-student",
    )

    # Define one Canvas module.
    content_data = {
        "user": user,
        "canvas_course_id": 42,
        "canvas_content_id": 101,
        "course": "CS 4300",
        "content_type": "module",
        "title": "Midterm Preparation",
        "canvas_url": (
            "https://canvas.example.edu/courses/42/modules#module_101"
        ),
    }

    # Save the original module.
    CourseContent.objects.create(**content_data)

    # Attempting to save the same module twice should fail.
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            CourseContent.objects.create(**content_data)


@pytest.mark.django_db
def test_different_content_types_can_share_canvas_id():
    """Different content types may have overlapping Canvas identifiers."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="shared-content-id-student",
    )

    # Store a module with Canvas ID 101.
    CourseContent.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type="module",
        title="Week 5",
        canvas_url=(
            "https://canvas.example.edu/courses/42/modules#module_101"
        ),
    )

    # Store a page with the same Canvas ID.
    CourseContent.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type="page",
        title="Midterm Review",
        body="Review recursion.",
        canvas_url=(
            "https://canvas.example.edu/courses/42/pages/midterm-review"
        ),
    )

    # Both records should exist independently.
    assert CourseContent.objects.filter(
        user=user,
        canvas_course_id=42,
        canvas_content_id=101,
    ).count() == 2
