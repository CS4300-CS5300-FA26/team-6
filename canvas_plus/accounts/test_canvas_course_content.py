"""Tests for retrieving searchable course content from Canvas."""

from unittest.mock import Mock, patch
import pytest
from accounts import canvas_client

@pytest.mark.unit
def test_list_course_modules(settings):
    """Retrieve modules belonging to a Canvas course."""

    # Configure a fictional Canvas host for testing.
    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate a successful Canvas API response.
    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = [
        {
            "id": 101,
            "name": "Midterm Preparation",
        },
        {
            "id": 102,
            "name": "Week 5",
        },
    ]

    # Mock the HTTP request so no live Canvas requests are made.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ) as mock_get:

        # Retrieve modules from Canvas course 42.
        modules = canvas_client.list_course_modules(
            token="test-token",
            course_id=42,
        )

    # Verify the returned module information.
    assert modules == [
        {"id": 101, "name": "Midterm Preparation"},
        {"id": 102, "name": "Week 5"},
    ]

    # Verify the correct Canvas API endpoint was requested.
    assert mock_get.call_args.args[0] == (
        "https://canvas.example.edu/api/v1/courses/42/modules"
    )

@pytest.mark.unit
def test_list_course_modules_follows_pagination(settings):
    """Modules from multiple API response pages should be returned."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate the first page containing a link to the second page.
    first_response = Mock()
    first_response.status_code = 200
    first_response.links = {
        "next": {
            "url": (
                "https://canvas.example.edu/api/v1/courses/42/modules?page=2"
            ),
        },
    }
    first_response.json.return_value = [
        {"id": 101, "name": "Week 1"},
    ]

    # Simulate the final page with no additional pagination links.
    second_response = Mock()
    second_response.status_code = 200
    second_response.links = {}
    second_response.json.return_value = [
        {"id": 102, "name": "Midterm Preparation"},
    ]

    # Return both responses in the order they are requested.
    with patch(
        "accounts.canvas_client.requests.get",
        side_effect=[first_response, second_response],
    ) as mock_get:
        modules = canvas_client.list_course_modules(
            token="test-token",
            course_id=42,
        )

    # Verify modules from both pages were collected.
    assert modules == [
        {"id": 101, "name": "Week 1"},
        {"id": 102, "name": "Midterm Preparation"},
    ]

    # Confirm both API pages were requested.
    assert mock_get.call_count == 2

    # Subsequent requests must use the provided pagination URL.
    assert mock_get.call_args.args[0] == (
        "https://canvas.example.edu/api/v1/courses/42/modules?page=2"
    )

@pytest.mark.unit
def test_list_course_modules_returns_empty_list(settings):
    """A course without modules should return an empty list."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate a course containing no modules.
    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = []

    # Retrieve modules without contacting Canvas.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        modules = canvas_client.list_course_modules(
            token="test-token",
            course_id=42,
        )

    # An empty course is valid and should not raise an error.
    assert isinstance(modules, list)
    assert not modules

@pytest.mark.unit
@pytest.mark.parametrize(
    "invalid_module",
    [
        {"id": 101},
        {"name": "Midterm Review"},
        {"id": -1, "name": "Invalid Module"},
        {"id": True, "name": "Invalid Module"},
        {"id": 101, "name": None},
        {"id": "101", "name": "Invalid Module"},
    ],
)
def test_list_course_modules_rejects_invalid_data(
    settings,
    invalid_module,
):
    """Malformed Canvas module records should be rejected."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate Canvas returning an invalid module record.
    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = [invalid_module]

    # Invalid external data must not reach the local search index.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        with pytest.raises(canvas_client.CanvasAPIError):
            canvas_client.list_course_modules(
                token="test-token",
                course_id=42,
            )

@pytest.mark.unit
def test_list_course_modules_handles_api_failure(settings):
    """A failed Canvas request should raise the shared API error."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate Canvas returning an internal server error.
    response = Mock()
    response.status_code = 500

    # Confirm the existing Canvas error-handling mechanism is used.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        with pytest.raises(canvas_client.CanvasAPIError):
            canvas_client.list_course_modules(
                token="test-token",
                course_id=42,
            )

@pytest.mark.unit
def test_list_course_pages_includes_body(settings):
    """Retrieve Canvas pages with their titles and body content."""

    # Configure the fictional Canvas host.
    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate Canvas returning two published course pages.
    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = [
        {
            "page_id": 201,
            "url": "midterm-review",
            "title": "Midterm Review",
            "body": "<p>Review recursion before the exam.</p>",
        },
        {
            "page_id": 202,
            "url": "study-guide",
            "title": "Study Guide",
            "body": "<p>Complete the practice problems.</p>",
        },
    ]

    # Mock the HTTP request to avoid contacting Canvas.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ) as mock_get:
        pages = canvas_client.list_course_pages(
            token="test-token",
            course_id=42,
        )

    # Verify that page identifiers, titles, URLs, and bodies are retained.
    assert pages == [
        {
            "page_id": 201,
            "url": "midterm-review",
            "title": "Midterm Review",
            "body": "<p>Review recursion before the exam.</p>",
        },
        {
            "page_id": 202,
            "url": "study-guide",
            "title": "Study Guide",
            "body": "<p>Complete the practice problems.</p>",
        },
    ]

    # Verify the correct Canvas API endpoint was requested.
    assert mock_get.call_args.args[0] == (
        "https://canvas.example.edu/api/v1/courses/42/pages"
    )

    # Confirm that the request explicitly includes page bodies
    # and restricts retrieval to published pages.
    params = mock_get.call_args.kwargs["params"]

    assert params["include[]"] == "body"
    assert params["published"] is True

@pytest.mark.unit
def test_list_course_pages_follows_pagination(settings):
    """Course pages should be retrieved across multiple API responses."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate the first page of results.
    first_response = Mock()
    first_response.status_code = 200
    first_response.links = {
        "next": {
            "url": (
                "https://canvas.example.edu/api/v1/courses/42/pages?page=2"
            ),
        },
    }
    first_response.json.return_value = [
        {
            "page_id": 201,
            "url": "week-one",
            "title": "Week One",
            "body": "<p>Introduction to the course.</p>",
        },
    ]

    # Simulate the final page of results.
    second_response = Mock()
    second_response.status_code = 200
    second_response.links = {}
    second_response.json.return_value = [
        {
            "page_id": 202,
            "url": "midterm-review",
            "title": "Midterm Review",
            "body": "<p>Study recursion.</p>",
        },
    ]

    # Return both responses without contacting Canvas.
    with patch(
        "accounts.canvas_client.requests.get",
        side_effect=[first_response, second_response],
    ) as mock_get:
        pages = canvas_client.list_course_pages(
            token="test-token",
            course_id=42,
        )

    # Confirm that both pages were retrieved.
    assert len(pages) == 2
    assert pages[0]["title"] == "Week One"
    assert pages[1]["title"] == "Midterm Review"
    assert pages[1]["body"] == "<p>Study recursion.</p>"
    assert mock_get.call_count == 2

@pytest.mark.unit
def test_list_course_pages_allows_missing_body(settings):
    """A page without body content should still be searchable by title."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate a Canvas page without body content.
    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = [
        {
            "page_id": 201,
            "url": "study-guide",
            "title": "Study Guide",
        },
    ]

    # Retrieve the page using a mocked API request.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        pages = canvas_client.list_course_pages(
            token="test-token",
            course_id=42,
        )

    # Missing body content should not prevent title-based searching.
    assert pages == [
        {
            "page_id": 201,
            "url": "study-guide",
            "title": "Study Guide",
            "body": None,
        },
    ]

@pytest.mark.unit
@pytest.mark.parametrize(
    "invalid_page",
    [
        {"url": "study-guide", "title": "Study Guide"},
        {"page_id": -1, "url": "study-guide", "title": "Study Guide"},
        {"page_id": True, "url": "study-guide", "title": "Study Guide"},
        {"page_id": 201, "url": "", "title": "Study Guide"},
        {"page_id": 201, "url": "study-guide", "title": None},
        {
            "page_id": 201,
            "url": "study-guide",
            "title": "Study Guide",
            "body": 123,
        },
    ],
)
def test_list_course_pages_rejects_invalid_data(
    settings,
    invalid_page,
):
    """Malformed Canvas page records should be rejected."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate Canvas returning malformed page information.
    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = [invalid_page]

    # Invalid records must not reach the local search index.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        with pytest.raises(canvas_client.CanvasAPIError):
            canvas_client.list_course_pages(
                token="test-token",
                course_id=42,
            )

@pytest.mark.unit
def test_list_course_pages_handles_api_failure(settings):
    """Failed page requests should raise the shared Canvas API error."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate Canvas returning an internal server error.
    response = Mock()
    response.status_code = 500

    # Confirm that the existing API error handling is used.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        with pytest.raises(canvas_client.CanvasAPIError):
            canvas_client.list_course_pages(
                token="test-token",
                course_id=42,
            )

@pytest.mark.unit
def test_list_course_announcements(settings):
    """Retrieve searchable announcements for a Canvas course."""

    # Configure the fictional Canvas host.
    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate Canvas returning two course announcements.
    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = [
        {
            "id": 301,
            "title": "Midterm Exam Instructions",
            "message": "<p>Bring your calculator to the exam.</p>",
            "context_code": "course_42",
            "html_url": (
                "https://canvas.example.edu/courses/42/"
                "discussion_topics/301"
            ),
        },
        {
            "id": 302,
            "title": "Assignment Reminder",
            "message": "<p>Submit your research paper by Friday.</p>",
            "context_code": "course_42",
            "html_url": (
                "https://canvas.example.edu/courses/42/"
                "discussion_topics/302"
            ),
        },
    ]

    # Mock the HTTP request to avoid contacting Canvas.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ) as mock_get:
        announcements = canvas_client.list_course_announcements(
            token="test-token",
            course_id=42,
        )

    # Verify the searchable announcement information.
    assert announcements == [
        {
            "id": 301,
            "title": "Midterm Exam Instructions",
            "message": "<p>Bring your calculator to the exam.</p>",
            "html_url": (
                "https://canvas.example.edu/courses/42/"
                "discussion_topics/301"
            ),
        },
        {
            "id": 302,
            "title": "Assignment Reminder",
            "message": "<p>Submit your research paper by Friday.</p>",
            "html_url": (
                "https://canvas.example.edu/courses/42/"
                "discussion_topics/302"
            ),
        },
    ]

    # Confirm the correct Canvas API endpoint was requested.
    assert mock_get.call_args.args[0] == (
        "https://canvas.example.edu/api/v1/announcements"
    )

    # Verify the request is scoped to the requested course
    # and includes published announcements beyond the default date range.
    params = mock_get.call_args.kwargs["params"]

    assert params["context_codes[]"] == "course_42"
    assert params["active_only"] is True
    assert params["start_date"] == "1970-01-01"
    assert "end_date" in params

@pytest.mark.unit
def test_list_course_announcements_follows_pagination(settings):
    """Announcements should be retrieved across multiple API pages."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate the first page with a link to the next page.
    first_response = Mock()
    first_response.status_code = 200
    first_response.links = {
        "next": {
            "url": (
                "https://canvas.example.edu/api/v1/announcements?page=2"
            ),
        },
    }
    first_response.json.return_value = [
        {
            "id": 301,
            "title": "Midterm Reminder",
            "message": "<p>Study recursion.</p>",
            "context_code": "course_42",
            "html_url": (
                "https://canvas.example.edu/courses/42/"
                "discussion_topics/301"
            ),
        },
    ]

    # Simulate the final page of announcements.
    second_response = Mock()
    second_response.status_code = 200
    second_response.links = {}
    second_response.json.return_value = [
        {
            "id": 302,
            "title": "Final Exam Reminder",
            "message": "<p>Bring your calculator.</p>",
            "context_code": "course_42",
            "html_url": (
                "https://canvas.example.edu/courses/42/"
                "discussion_topics/302"
            ),
        },
    ]

    # Retrieve both pages without contacting Canvas.
    with patch(
        "accounts.canvas_client.requests.get",
        side_effect=[first_response, second_response],
    ) as mock_get:
        announcements = canvas_client.list_course_announcements(
            token="test-token",
            course_id=42,
        )

    # Confirm announcements from both pages were returned.
    assert len(announcements) == 2
    assert announcements[0]["title"] == "Midterm Reminder"
    assert announcements[1]["title"] == "Final Exam Reminder"
    assert mock_get.call_count == 2

@pytest.mark.unit
def test_list_course_announcements_returns_empty_list(settings):
    """A course without announcements should return an empty list."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate a course without any announcements.
    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = []

    # Retrieve announcements using a mocked Canvas response.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        announcements = canvas_client.list_course_announcements(
            token="test-token",
            course_id=42,
        )

    # An empty response is valid.
    assert isinstance(announcements, list)
    assert not announcements

@pytest.mark.unit
@pytest.mark.parametrize(
    "invalid_fields",
    [
        {"id": -1},
        {"id": True},
        {"id": "301"},
        {"title": None},
        {"message": 123},
        {"context_code": "course_99"},
        {"html_url": None},
        {"html_url": "https://untrusted.example.com/announcement"},
        {"html_url": "javascript:alert(1)"},
    ],
)
def test_list_course_announcements_rejects_invalid_data(
    settings,
    invalid_fields,
):
    """Invalid announcement records and unsafe URLs should be rejected."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Start with a valid Canvas announcement.
    announcement = {
        "id": 301,
        "title": "Midterm Reminder",
        "message": "<p>Study recursion.</p>",
        "context_code": "course_42",
        "html_url": (
            "https://canvas.example.edu/courses/42/"
            "discussion_topics/301"
        ),
    }

    # Replace one field with invalid data for each test case.
    announcement.update(invalid_fields)

    response = Mock()
    response.status_code = 200
    response.links = {}
    response.json.return_value = [announcement]

    # Reject invalid external data before it reaches the search index.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        with pytest.raises(canvas_client.CanvasAPIError):
            canvas_client.list_course_announcements(
                token="test-token",
                course_id=42,
            )

@pytest.mark.unit
def test_list_course_announcements_handles_api_failure(settings):
    """Failed announcement requests should raise the shared API error."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Simulate a Canvas server failure.
    response = Mock()
    response.status_code = 500

    # Confirm the existing Canvas error-handling behavior is preserved.
    with patch(
        "accounts.canvas_client.requests.get",
        return_value=response,
    ):
        with pytest.raises(canvas_client.CanvasAPIError):
            canvas_client.list_course_announcements(
                token="test-token",
                course_id=42,
            )
