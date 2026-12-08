"""Tests for keyword searching locally indexed Canvas course content."""

from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model
from django.urls import reverse

from assignments.models import Assignment
from courses.models import CourseContent

from courses.sync import (
    index_canvas_course_content,
    sync_canvas_course_content,
)


@pytest.fixture(name="search_student")
def fixture_search_student(client):
    """Create and authenticate a student for keyword search tests."""

    # Create the student and authenticate the test client.
    user = get_user_model().objects.create_user(
        username="course-search-student",
    )

    client.force_login(user)

    return user


@pytest.mark.django_db
@pytest.mark.parametrize(
    "search_case",
    [
        ("module", "Software Testing", "", "testing"),
        (
            "page",
            "Recursion Review",
            "Review course material.",
            "recursion",
        ),
        (
            "page",
            "Study Guide",
            "Review binary search algorithms.",
            "binary",
        ),
        (
            "announcement",
            "Midterm Reminder",
            "Bring your calculator.",
            "midterm",
        ),
        (
            "announcement",
            "Exam Instructions",
            "Study vulnerability scoring.",
            "vulnerability",
        ),
    ],
)
def test_search_matches_course_content(
    client,
    search_student,
    search_case,
):
    """Keyword search should match all supported Canvas content types."""

    # Unpack the content fields and keyword for this test case.
    content_type, title, body, search_term = search_case

    # Create locally indexed course content.
    CourseContent.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type=content_type,
        title=title,
        body=body,
        canvas_url="https://canvas.example.edu/courses/42",
    )

    # Search using the existing keyword search endpoint.
    response = client.get(
        reverse("search_assignments"),
        {"q": search_term},
    )

    # Verify the search completed successfully.
    assert response.status_code == 200

    # Verify the matching content is included in the results.
    results = response.context["search_results"]

    assert len(results) == 1
    assert results[0]["title"] == title
    assert results[0]["course"] == "CS 4300"
    assert results[0]["content_type"] == content_type.capitalize()
    assert results[0]["canvas_url"] == (
        "https://canvas.example.edu/courses/42"
    )

@pytest.mark.django_db
def test_search_returns_mixed_content_types(client, search_student):
    """Keyword search should return all four supported content types."""

    # Create a matching assignment.
    Assignment.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_assignment_id=501,
        course="CS 4300",
        title="Testing Assignment",
        description="Complete the assignment.",
        sync_state="synced",
    )

    # Create matching modules, pages, and announcements.
    for content_id, content_type in enumerate(
        ["module", "page", "announcement"],
        start=101,
    ):
        CourseContent.objects.create(
            user=search_student,
            canvas_course_id=42,
            canvas_content_id=content_id,
            course="CS 4300",
            content_type=content_type,
            title=f"Testing {content_type}",
            canvas_url="https://canvas.example.edu/courses/42",
        )

    # Search across all locally indexed content.
    response = client.get(
        reverse("search_assignments"),
        {"q": "testing"},
    )

    results = response.context["search_results"]

    # Verify all four content types are represented.
    assert len(results) == 4

    assert {result["content_type"] for result in results} == {
        "Assignment",
        "Module",
        "Page",
        "Announcement",
    }

@pytest.mark.django_db
def test_search_excludes_other_students_content(
    client,
    search_student,
):
    """Students must not see another student's indexed content."""

    # Create another student.
    other_user = get_user_model().objects.create_user(
        username="other-search-student",
    )

    # Create matching content owned by each student.
    for user, title in [
        (search_student, "Testing My Page"),
        (other_user, "Testing Private Page"),
    ]:
        CourseContent.objects.create(
            user=user,
            canvas_course_id=42,
            canvas_content_id=201,
            course="CS 4300",
            content_type="page",
            title=title,
            canvas_url="https://canvas.example.edu/courses/42",
        )

    # Search while authenticated as the original student.
    response = client.get(
        reverse("search_assignments"),
        {"q": "testing"},
    )

    results = response.context["search_results"]

    # Only the authenticated student's content should appear.
    assert len(results) == 1
    assert results[0]["title"] == "Testing My Page"

@pytest.mark.django_db
def test_course_content_search_is_case_insensitive(
    client,
    search_student,
):
    """Search terms should match regardless of capitalization."""

    # Create a page containing mixed-case searchable content.
    CourseContent.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_content_id=201,
        course="CS 4300",
        content_type="page",
        title="Study Guide",
        body="Review Software TESTING concepts.",
        canvas_url="https://canvas.example.edu/courses/42",
    )

    # Search using a different capitalization.
    response = client.get(
        reverse("search_assignments"),
        {"q": "tEsTiNg"},
    )

    results = response.context["search_results"]

    # Verify the page was found.
    assert len(results) == 1
    assert results[0]["title"] == "Study Guide"

@pytest.mark.django_db
def test_search_matches_modules_by_title_only(
    client,
    search_student,
):
    """Module body content must not produce module search matches."""

    # Create a module whose title does not match the search term.
    CourseContent.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type="module",
        title="Week Five",
        body="Recursion",
        canvas_url="https://canvas.example.edu/courses/42/modules",
    )

    # Create a page whose body matches the search term.
    CourseContent.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_content_id=201,
        course="CS 4300",
        content_type="page",
        title="Study Guide",
        body="Review recursion before the exam.",
        canvas_url="https://canvas.example.edu/courses/42/pages/study",
    )

    # Search for a term appearing in both stored bodies.
    response = client.get(
        reverse("search_assignments"),
        {"q": "recursion"},
    )

    results = response.context["search_results"]

    # Only the page should match because modules are title-only.
    assert len(results) == 1
    assert results[0]["content_type"] == "Page"
    assert results[0]["title"] == "Study Guide"

@pytest.mark.django_db
def test_search_uses_locally_indexed_content(
    client,
    search_student,
):
    """Keyword search should work without contacting Canvas."""

    # Create locally indexed searchable content.
    CourseContent.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_content_id=301,
        course="CS 4300",
        content_type="announcement",
        title="Exam Reminder",
        body="Study software testing.",
        canvas_url="https://canvas.example.edu/courses/42",
    )

    # Prevent outbound HTTP requests during the search.
    with patch(
        "requests.sessions.Session.request",
        side_effect=AssertionError(
            "Search must not contact Canvas"
        ),
    ) as mock_request:
        response = client.get(
            reverse("search_assignments"),
            {"q": "testing"},
        )

    # Verify the search succeeded without network requests.
    assert response.status_code == 200
    assert len(response.context["search_results"]) == 1

    mock_request.assert_not_called()

@pytest.mark.django_db
@pytest.mark.parametrize(
    "content_type,title",
    [
        ("module", "Testing Module"),
        ("page", "Testing Study Guide"),
        ("announcement", "Testing Exam Reminder"),
    ],
)
def test_search_displays_course_content(
    client,
    search_student,
    content_type,
    title,
):
    """Search results should display content details and Canvas links."""

    # Define the original Canvas content URL.
    canvas_url = (
        "https://canvas.example.edu/courses/42/"
        "content/101"
    )

    # Create searchable course content.
    CourseContent.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type=content_type,
        title=title,
        canvas_url=canvas_url,
    )

    # Retrieve the rendered search results page.
    response = client.get(
        reverse("search_assignments"),
        {"q": "testing"},
    )

    # Convert the response into searchable HTML.
    html = response.content.decode()

    # Verify the content title, course, and type are displayed.
    assert response.status_code == 200
    assert f"<h2>{title}</h2>" in html
    assert "Course: CS 4300" in html
    assert f"Type: {content_type.capitalize()}" in html

    # Verify the original content can be opened in a new tab.
    assert f'href="{canvas_url}"' in html
    assert 'target="_blank"' in html
    assert 'rel="noopener noreferrer"' in html

@pytest.mark.django_db
@pytest.mark.usefixtures("search_student")
def test_search_page_displays_updated_heading(client):
    """The search page should reflect all supported content types."""

    # Open the search page without submitting a keyword.
    response = client.get(reverse("search_assignments"))

    # Convert the response into searchable HTML.
    html = response.content.decode()

    # Verify the updated heading and search instructions.
    assert response.status_code == 200
    assert "<h1>Search Course Content</h1>" in html
    assert 'placeholder="Search course content"' in html
    assert "Enter a search term" in html

@pytest.mark.django_db
def test_search_displays_assignment_type(
    client,
    search_student,
):
    """Existing assignments should also display their content type."""

    # Create a locally synchronized assignment.
    Assignment.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_assignment_id=501,
        course="CS 4300",
        title="Testing Assignment",
        description="Complete the assignment.",
        sync_state="synced",
    )

    # Search for the assignment.
    response = client.get(
        reverse("search_assignments"),
        {"q": "testing"},
    )

    # Verify existing assignment details and the new type label.
    html = response.content.decode()

    assert response.status_code == 200
    assert "<h2>Testing Assignment</h2>" in html
    assert "Course: CS 4300" in html
    assert "Type: Assignment" in html

@pytest.mark.django_db
@pytest.mark.parametrize(
    "content_type",
    ["module", "page", "announcement"],
)
def test_search_excludes_deleted_course_content(
    client,
    search_student,
    content_type,
):
    """Deleted Canvas content should disappear from search results."""

    # Create previously indexed Canvas content.
    CourseContent.objects.create(
        user=search_student,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type=content_type,
        title="Testing Course Content",
        canvas_url="https://canvas.example.edu/courses/42",
    )

    # Confirm the indexed content is initially searchable.
    response = client.get(
        reverse("search_assignments"),
        {"q": "testing"},
    )

    assert response.status_code == 200
    assert len(response.context["search_results"]) == 1

    # Simulate successful Canvas retrieval after content was deleted.
    sync_canvas_course_content(
        user=search_student,
        course={"id": 42, "name": "CS 4300"},
        modules=[],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Repeat the same search after synchronization.
    response = client.get(
        reverse("search_assignments"),
        {"q": "testing"},
    )

    # Verify the deleted content no longer appears.
    assert response.status_code == 200
    assert not response.context["search_results"]
    assert "No results for 'testing'" in response.content.decode()

@pytest.mark.django_db
def test_search_excludes_inactive_course_content(
    client,
    search_student,
):
    """Search should exclude content from courses no longer active."""

    # Create indexed content belonging to two courses.
    for course_id in [42, 43]:
        CourseContent.objects.create(
            user=search_student,
            canvas_course_id=course_id,
            canvas_content_id=101,
            course=f"Course {course_id}",
            content_type="module",
            title=f"Testing Module {course_id}",
            canvas_url=(
                f"https://canvas.example.edu/courses/{course_id}"
            ),
        )

    # Confirm both courses initially appear in search results.
    response = client.get(
        reverse("search_assignments"),
        {"q": "testing"},
    )

    assert response.status_code == 200
    assert len(response.context["search_results"]) == 2

    # Simulate Canvas returning only course 42 as active.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            return_value=[
                {"id": 101, "name": "Testing Module 42"},
            ],
        ),
        patch(
            "courses.sync.list_course_pages",
            return_value=[],
        ),
        patch(
            "courses.sync.list_course_announcements",
            return_value=[],
        ),
    ):
        index_canvas_course_content(
            user=search_student,
            token="test-token",
            courses=[{"id": 42, "name": "Course 42"}],
        )

    # Repeat the search after inactive-course reconciliation.
    response = client.get(
        reverse("search_assignments"),
        {"q": "testing"},
    )

    results = response.context["search_results"]

    # Only content from the remaining active course should appear.
    assert response.status_code == 200
    assert len(results) == 1
    assert results[0]["title"] == "Testing Module 42"
    assert results[0]["course"] == "Course 42"
