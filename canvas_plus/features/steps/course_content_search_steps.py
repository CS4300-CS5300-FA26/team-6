"""Behave step definitions for Canvas course content search."""
# Behave registers its step decorators dynamically.
# Pylint cannot correctly infer their callable behavior.
# pylint: disable=not-callable

from behave import given, when, then
from django.contrib.auth import get_user_model
from django.urls import reverse

from accounts.models import CanvasConnection
from assignments.models import Assignment
from courses.models import CourseContent
from courses.sync import (
    index_canvas_course_content,
    sync_canvas_course_content,
)

from unittest.mock import patch


@given("I am an authenticated course content search student")
def step_authenticated_content_student(context):
    """Create and authenticate a student for course content search."""

    # Create the student who owns the indexed content.
    context.user = get_user_model().objects.create_user(
        username="course-content-search-student",
    )

    # Create a Canvas connection for direct assignment links.
    CanvasConnection.objects.create(
        user=context.user,
        canvas_url="https://canvas.example.edu",
    )

    # Authenticate using the existing Django test client.
    context.test.client.force_login(context.user)

    # Assign unique identifiers to indexed content.
    context.next_content_id = 100


def _create_content(context, content_type, title, body=""):
    """Create a locally indexed Canvas content record."""

    # Generate a unique identifier for each content item.
    context.next_content_id += 1
    content_id = context.next_content_id

    # Construct a Canvas link appropriate for the content type.
    course_url = "https://canvas.example.edu/courses/42"

    if content_type == "module":
        canvas_url = (
            f"{course_url}/modules#module_{content_id}"
        )
    elif content_type == "page":
        canvas_url = f"{course_url}/pages/page-{content_id}"
    else:
        canvas_url = (
            f"{course_url}/discussion_topics/{content_id}"
        )

    # Store the content in the student's local search index.
    return CourseContent.objects.create(
        user=context.user,
        canvas_course_id=42,
        canvas_content_id=content_id,
        course="CS 4300",
        content_type=content_type,
        title=title,
        body=body,
        canvas_url=canvas_url,
    )


@given('an indexed module named "{title}"')
def step_indexed_module(context, title):
    """Create a searchable Canvas module."""

    # Modules are indexed by name only.
    _create_content(context, "module", title)


@given('an indexed page named "{title}" with body "{body}"')
def step_indexed_page(context, title, body):
    """Create a searchable Canvas page."""

    # Pages are indexed by title and body.
    _create_content(context, "page", title, body)


@given(
    'an indexed announcement named "{title}" with message "{message}"'
)
def step_indexed_announcement(context, title, message):
    """Create a searchable Canvas announcement."""

    # Announcements are indexed by title and message.
    _create_content(context, "announcement", title, message)


@given('an indexed assignment named "{title}"')
def step_indexed_assignment(context, title):
    """Create a synchronized Canvas assignment."""

    # Generate a unique Canvas assignment identifier.
    context.next_content_id += 1

    # Store the assignment using the existing assignment model.
    Assignment.objects.create(
        user=context.user,
        canvas_course_id=42,
        canvas_assignment_id=context.next_content_id,
        course="CS 4300",
        title=title,
        description="Complete the assignment.",
        sync_state="synced",
    )


@when('I search course content for "{search_term}"')
def step_search_course_content(context, search_term):
    """Submit a keyword search through the existing search endpoint."""

    # Execute a real Django request as the authenticated student.
    context.response = context.test.client.get(
        reverse("search_assignments"),
        {"q": search_term},
    )

    # Confirm the search page loaded successfully.
    assert context.response.status_code == 200


def _find_result_article(context, title):
    """Locate the rendered HTML article for a specific result."""

    # Extract the rendered search results.
    html = context.response.content.decode()

    # Find the article containing the requested result title.
    for article in html.split("<article>")[1:]:
        article = article.split("</article>", 1)[0]

        if f"<h2>{title}</h2>" in article:
            return article

    # Return an empty value when no matching result exists.
    return ""


@then('I should see "{title}" as a "{content_type}" result')
@then('I should see "{title}" as an "{content_type}" result')
def step_verify_content_result(context, title, content_type):
    """Verify the search result displays its title, course, and type."""

    # Locate the specific result in the rendered page.
    article = _find_result_article(context, title)

    assert article, f"Search result not found: {title}"

    # Verify the correct content type and course are displayed
    # within the same search result.
    assert f"Type: {content_type}" in article
    assert "Course: CS 4300" in article


@then('I should not see "{title}" in course content search results')
def step_verify_content_excluded(context, title):
    """Verify unrelated content is excluded from search results."""

    # The specified content must not appear as a search result.
    assert not _find_result_article(context, title)


@then('the "{title}" result should open in Canvas in a new tab')
def step_verify_canvas_link(context, title):
    """Verify the search result links to its original Canvas content."""

    # Retrieve the expected Canvas URL from the local content index.
    content = CourseContent.objects.get(
        user=context.user,
        title=title,
    )

    # Locate the corresponding rendered search result.
    article = _find_result_article(context, title)

    assert article, f"Search result not found: {title}"

    # Verify the direct URL and safe new-tab attributes.
    assert f'href="{content.canvas_url}"' in article
    assert 'target="_blank"' in article
    assert 'rel="noopener noreferrer"' in article

@when("Canvas no longer returns the indexed course content")
def step_canvas_content_removed(context):
    """Reconcile indexed content after its removal from Canvas."""

    # Simulate successful retrieval of a course whose previous
    # modules, pages, and announcements are no longer available.
    sync_canvas_course_content(
        user=context.user,
        course={"id": 42, "name": "CS 4300"},
        modules=[],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )


@when("Canvas reports that I have no active courses")
def step_canvas_no_active_courses(context):
    """Reconcile indexed content after course enrollment ends."""

    # Mock the configured Canvas host and simulate a successfully
    # retrieved empty list of active courses.
    with patch(
        "courses.sync.canvas_base_url",
        return_value="https://canvas.example.edu",
    ):
        index_canvas_course_content(
            user=context.user,
            token="test-token",
            courses=[],
        )

@then('I should see a course content no-results message for "{search_term}"')
def step_verify_no_content_results(context, search_term):
    """Verify the user receives feedback when no content matches."""

    # Retrieve the rendered search page.
    html = context.response.content.decode()

    # Verify the expected no-results message is displayed.
    assert f"No results for '{search_term}'" in html

    # Confirm no search results were returned.
    assert not context.response.context["search_results"]