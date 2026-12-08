"""Tests for synchronizing searchable Canvas course content."""

from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model
from django.core.cache import cache

from accounts.canvas_client import (
    CanvasAPIError,
    CanvasAuthenticationError,
)
from accounts.models import CanvasConnection
from courses.models import CourseContent
from courses.sync import (
    index_canvas_course_content,
    index_canvas_course_content_if_needed,
    sync_canvas_course_content,
)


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

@pytest.mark.django_db
def test_sync_keeps_student_content_separate():
    """Synchronizing one student's content must not affect another."""

    # Create two students enrolled in the same course.
    first_user = get_user_model().objects.create_user(
        username="first-sync-student",
    )
    second_user = get_user_model().objects.create_user(
        username="second-sync-student",
    )

    course = {"id": 42, "name": "CS 4300"}

    # Synchronize content for the first student.
    sync_canvas_course_content(
        user=first_user,
        course=course,
        modules=[{"id": 101, "name": "Original Module"}],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Synchronize content for the second student.
    sync_canvas_course_content(
        user=second_user,
        course=course,
        modules=[{"id": 101, "name": "Updated Module"}],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Verify each student has an independent record.
    assert CourseContent.objects.count() == 2

    assert CourseContent.objects.get(
        user=first_user,
    ).title == "Original Module"

    assert CourseContent.objects.get(
        user=second_user,
    ).title == "Updated Module"

@pytest.mark.django_db
def test_sync_converts_html_to_searchable_text():
    """HTML content should be converted into readable plain text."""

    # Create the student and course.
    user = get_user_model().objects.create_user(
        username="html-sync-student",
    )

    course = {"id": 42, "name": "CS 4300"}

    # Synchronize a page containing HTML tags and entities.
    sync_canvas_course_content(
        user=user,
        course=course,
        modules=[],
        pages=[
            {
                "page_id": 201,
                "url": "study-guide",
                "title": "Study Guide",
                "body": (
                    "<p>Review <strong>sorting</strong>"
                    " &amp; searching.</p>"
                ),
            },
        ],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Verify only searchable text remains.
    content = CourseContent.objects.get(user=user)

    assert content.body == "Review sorting & searching."

@pytest.mark.django_db
def test_sync_encodes_page_url():
    """Special characters in page slugs should be URL encoded."""

    # Create the student and course.
    user = get_user_model().objects.create_user(
        username="url-sync-student",
    )

    course = {"id": 42, "name": "CS 4300"}

    # Synchronize a page containing special URL characters.
    sync_canvas_course_content(
        user=user,
        course=course,
        modules=[],
        pages=[
            {
                "page_id": 201,
                "url": "week 5/review#exam",
                "title": "Exam Review",
                "body": "Review course material.",
            },
        ],
        announcements=[],
        base_url="https://canvas.example.edu/",
    )

    # Verify special characters cannot alter the URL structure.
    content = CourseContent.objects.get(user=user)

    assert content.canvas_url == (
        "https://canvas.example.edu/courses/42/"
        "pages/week%205%2Freview%23exam"
    )

@pytest.mark.django_db
def test_sync_rolls_back_partial_database_changes():
    """A synchronization failure should roll back partial changes."""

    # Create the student and course.
    user = get_user_model().objects.create_user(
        username="rollback-sync-student",
    )

    course = {"id": 42, "name": "CS 4300"}

    # Preserve the original database operation.
    original_update = CourseContent.objects.update_or_create

    def fail_on_page(*args, **kwargs):
        """Simulate a failure after the module has been stored."""

        # Allow the module to be saved but reject the page.
        if kwargs.get("content_type") == "page":
            raise RuntimeError("Simulated synchronization failure")

        return original_update(*args, **kwargs)

    # Simulate a failure partway through synchronization.
    with patch(
        "courses.sync.CourseContent.objects.update_or_create",
        side_effect=fail_on_page,
    ):
        with pytest.raises(
            RuntimeError,
            match="Simulated synchronization failure",
        ):
            sync_canvas_course_content(
                user=user,
                course=course,
                modules=[
                    {"id": 101, "name": "Week 5"},
                ],
                pages=[
                    {
                        "page_id": 201,
                        "url": "study-guide",
                        "title": "Study Guide",
                        "body": "Review course material.",
                    },
                ],
                announcements=[],
                base_url="https://canvas.example.edu",
            )

    # The transaction should undo the previously saved module.
    assert CourseContent.objects.filter(user=user).count() == 0

@pytest.mark.django_db
def test_index_canvas_course_content():
    """Retrieve and index Canvas content across multiple courses."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="course-index-student",
    )

    # Simulate two active Canvas courses.
    courses = [
        {"id": 42, "name": "CS 4300"},
        {"id": 43, "name": "Cybersecurity Metrics"},
    ]

    # Simulate module retrieval for each course.
    modules = [
        [{"id": 101, "name": "Software Engineering"}],
        [{"id": 102, "name": "Vulnerability Metrics"}],
    ]

    # Simulate page retrieval for each course.
    pages = [
        [
            {
                "page_id": 201,
                "url": "software-review",
                "title": "Software Review",
                "body": "<p>Review software testing.</p>",
            },
        ],
        [
            {
                "page_id": 202,
                "url": "cvss-review",
                "title": "CVSS Review",
                "body": "<p>Review vulnerability scoring.</p>",
            },
        ],
    ]

    # Mock Canvas API retrieval without making network requests.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            side_effect=modules,
        ) as mock_modules,
        patch(
            "courses.sync.list_course_pages",
            side_effect=pages,
        ) as mock_pages,
        patch(
            "courses.sync.list_course_announcements",
            return_value=[],
        ) as mock_announcements,
    ):
        index_canvas_course_content(
            user=user,
            token="test-token",
            courses=courses,
        )

    # Verify all content types were requested for both courses.
    assert mock_modules.call_count == 2
    assert mock_pages.call_count == 2
    assert mock_announcements.call_count == 2

    # Verify the retrieved content was stored locally.
    assert CourseContent.objects.filter(user=user).count() == 4

    # Confirm content is associated with the correct courses.
    assert CourseContent.objects.filter(
        user=user,
        canvas_course_id=42,
    ).count() == 2

    assert CourseContent.objects.filter(
        user=user,
        canvas_course_id=43,
    ).count() == 2

    # Verify searchable content survived retrieval and indexing.
    assert CourseContent.objects.get(
        user=user,
        canvas_content_id=202,
        content_type="page",
    ).body == "Review vulnerability scoring."

@pytest.mark.django_db
def test_index_does_not_store_partial_course_content():
    """A failed API request should prevent partial course indexing."""

    # Create the student and course.
    user = get_user_model().objects.create_user(
        username="failed-index-student",
    )

    courses = [{"id": 42, "name": "CS 4300"}]

    # Allow module retrieval but simulate a failed page request.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            return_value=[{"id": 101, "name": "Week 5"}],
        ),
        patch(
            "courses.sync.list_course_pages",
            side_effect=CanvasAPIError("Canvas request failed"),
        ),
        patch(
            "courses.sync.list_course_announcements",
        ) as mock_announcements,
    ):
        # Verify the failed course is reported without aborting indexing.
        failed_courses = index_canvas_course_content(
            user=user,
            token="test-token",
            courses=courses,
        )

    assert failed_courses == [42]

    # No partial course content should have been stored.
    assert CourseContent.objects.filter(user=user).count() == 0

    # Further requests should not occur after the failure.
    mock_announcements.assert_not_called()

@pytest.mark.django_db
def test_index_handles_empty_course_list():
    """No active courses should result in no content requests."""

    # Create a student without active Canvas courses.
    user = get_user_model().objects.create_user(
        username="empty-index-student",
    )

    # Mock the API retrieval functions.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
        ) as mock_modules,
        patch(
            "courses.sync.list_course_pages",
        ) as mock_pages,
        patch(
            "courses.sync.list_course_announcements",
        ) as mock_announcements,
    ):
        index_canvas_course_content(
            user=user,
            token="test-token",
            courses=[],
        )

    # No course content requests should have been made.
    mock_modules.assert_not_called()
    mock_pages.assert_not_called()
    mock_announcements.assert_not_called()

    # No indexed records should exist.
    assert CourseContent.objects.filter(user=user).count() == 0

@pytest.mark.django_db
def test_index_reuses_canvas_session():
    """All content requests should reuse the provided HTTP session."""

    # Create the student and course.
    user = get_user_model().objects.create_user(
        username="session-index-student",
    )

    courses = [{"id": 42, "name": "CS 4300"}]

    # Simulate the application's existing HTTP session.
    session = object()

    # Mock each Canvas content retrieval function.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            return_value=[],
        ) as mock_modules,
        patch(
            "courses.sync.list_course_pages",
            return_value=[],
        ) as mock_pages,
        patch(
            "courses.sync.list_course_announcements",
            return_value=[],
        ) as mock_announcements,
    ):
        index_canvas_course_content(
            user=user,
            token="test-token",
            courses=courses,
            session=session,
        )

    # Verify every request received the same HTTP session.
    mock_modules.assert_called_once_with(
        "test-token", 42, session=session,
    )

    mock_pages.assert_called_once_with(
        "test-token", 42, session=session,
    )

    mock_announcements.assert_called_once_with(
        "test-token", 42, session=session,
    )

@pytest.mark.django_db
def test_successful_course_indexing_is_cached(settings):
    """Successful indexing should prevent redundant Canvas requests."""

    # Enable the project's existing in-memory cache configuration.
    settings.CACHES = settings.LOCMEM_CACHE

    # Clear cached values to isolate the test.
    cache.clear()

    # Create a student and their Canvas connection.
    user = get_user_model().objects.create_user(
        username="cached-index-student",
    )

    connection = CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
    )

    courses = [{"id": 42, "name": "CS 4300"}]

    # Mock the indexing function to avoid real API requests.
    with patch(
        "courses.sync.index_canvas_course_content",
        return_value=[],
    ) as mock_index:

        # The first request should perform indexing.
        first_result = index_canvas_course_content_if_needed(
            user=user,
            token="test-token",
            courses=courses,
            connection=connection,
        )

        # The second request should use the cached success state.
        second_result = index_canvas_course_content_if_needed(
            user=user,
            token="test-token",
            courses=courses,
            connection=connection,
        )

    # Verify indexing occurred only once.
    assert first_result == (True, [])
    assert second_result == (False, [])
    assert mock_index.call_count == 1

    cache.clear()

@pytest.mark.django_db
def test_failed_course_indexing_can_be_retried(settings):
    """Failed indexing should not prevent subsequent attempts."""

    # Enable the project's existing in-memory cache configuration.
    settings.CACHES = settings.LOCMEM_CACHE

    # Clear cached values to isolate the test.
    cache.clear()

    # Create a student and their Canvas connection.
    user = get_user_model().objects.create_user(
        username="retry-index-student",
    )

    connection = CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
    )

    courses = [{"id": 42, "name": "CS 4300"}]

    # Simulate an initial API failure followed by success.
    with patch(
        "courses.sync.index_canvas_course_content",
        side_effect=[
            RuntimeError("Synchronization failed"),
            [],
        ],
    ) as mock_index:

        # Unexpected failures must propagate and must not be cached.
        with pytest.raises(RuntimeError):
            index_canvas_course_content_if_needed(
                user=user,
                token="test-token",
                courses=courses,
                connection=connection,
            )

        # Confirm a subsequent attempt can succeed.
        result = index_canvas_course_content_if_needed(
            user=user,
            token="test-token",
            courses=courses,
            connection=connection,
        )

    # Verify the unexpected failure did not prevent a retry.
    assert result == (True, [])
    assert mock_index.call_count == 2

    cache.clear()

@pytest.mark.django_db
@pytest.mark.parametrize(
    "content_type",
    ["module", "page", "announcement"],
)
def test_sync_removes_deleted_course_content(content_type):
    """Content no longer returned by Canvas should be removed."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="stale-content-student",
    )

    course = {"id": 42, "name": "CS 4300"}

    # Simulate previously indexed Canvas content.
    stale_content = CourseContent.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type=content_type,
        title="Deleted Course Content",
        body="Previously searchable content.",
        canvas_url="https://canvas.example.edu/courses/42",
    )

    # Simulate successful Canvas retrieval where the deleted
    # content is no longer present in the returned collections.
    sync_canvas_course_content(
        user=user,
        course=course,
        modules=[],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Confirm the deleted content is removed from the local index.
    assert not CourseContent.objects.filter(
        pk=stale_content.pk,
    ).exists()

@pytest.mark.django_db
def test_sync_preserves_returned_course_content():
    """Reconciliation should remove only content missing from Canvas."""

    # Create the student and course.
    user = get_user_model().objects.create_user(
        username="preserved-content-student",
    )

    course = {"id": 42, "name": "CS 4300"}

    # Perform the initial synchronization with two modules.
    sync_canvas_course_content(
        user=user,
        course=course,
        modules=[
            {"id": 101, "name": "Active Module"},
            {"id": 102, "name": "Deleted Module"},
        ],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Simulate Canvas returning only the remaining active module.
    sync_canvas_course_content(
        user=user,
        course=course,
        modules=[
            {"id": 101, "name": "Active Module Updated"},
        ],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Verify only the active module remains indexed.
    records = CourseContent.objects.filter(
        user=user,
        canvas_course_id=42,
        content_type="module",
    )

    assert records.count() == 1

    # Confirm the remaining module was also updated correctly.
    content = records.get()

    assert content.canvas_content_id == 101
    assert content.title == "Active Module Updated"

@pytest.mark.django_db
def test_index_removes_inactive_course_content():
    """Content from courses no longer active should be removed."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="inactive-course-student",
    )

    # Create content belonging to an active and an inactive course.
    for course_id in [42, 43]:
        CourseContent.objects.create(
            user=user,
            canvas_course_id=course_id,
            canvas_content_id=101,
            course=f"Course {course_id}",
            content_type="module",
            title="Week Five",
            canvas_url=(
                f"https://canvas.example.edu/courses/{course_id}/modules"
            ),
        )

    # Canvas now reports only course 42 as active.
    courses = [{"id": 42, "name": "Course 42"}]

    # Simulate successful content retrieval for the active course.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            return_value=[{"id": 101, "name": "Week Five"}],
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
            user=user,
            token="test-token",
            courses=courses,
        )

    # Verify content from the inactive course was removed.
    assert not CourseContent.objects.filter(
        user=user,
        canvas_course_id=43,
    ).exists()

    # Verify content from the active course remains available.
    assert CourseContent.objects.filter(
        user=user,
        canvas_course_id=42,
    ).count() == 1

@pytest.mark.django_db
def test_index_removes_content_when_no_active_courses():
    """A successful empty course list should clear old indexed content."""

    # Create a student with previously indexed course content.
    user = get_user_model().objects.create_user(
        username="no-active-courses-student",
    )

    CourseContent.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type="module",
        title="Previous Course Module",
        canvas_url="https://canvas.example.edu/courses/42/modules",
    )

    # Simulate a successfully retrieved empty active course list.
    with patch(
        "courses.sync.canvas_base_url",
        return_value="https://canvas.example.edu",
    ):
        index_canvas_course_content(
            user=user,
            token="test-token",
            courses=[],
        )

    # No previously indexed content should remain for this student.
    assert not CourseContent.objects.filter(user=user).exists()

@pytest.mark.django_db
def test_inactive_course_cleanup_preserves_other_students():
    """Inactive course cleanup must only affect the current student."""

    # Create two students with independently indexed content.
    first_user = get_user_model().objects.create_user(
        username="inactive-first-student",
    )

    second_user = get_user_model().objects.create_user(
        username="inactive-second-student",
    )

    # Both students previously had access to the same course.
    for user in [first_user, second_user]:
        CourseContent.objects.create(
            user=user,
            canvas_course_id=42,
            canvas_content_id=101,
            course="CS 4300",
            content_type="module",
            title="Week Five",
            canvas_url="https://canvas.example.edu/courses/42/modules",
        )

    # Only the first student no longer has active courses.
    with patch(
        "courses.sync.canvas_base_url",
        return_value="https://canvas.example.edu",
    ):
        index_canvas_course_content(
            user=first_user,
            token="test-token",
            courses=[],
        )

    # Verify the first student's stale content was removed.
    assert not CourseContent.objects.filter(
        user=first_user,
    ).exists()

    # Verify the second student's content remains untouched.
    assert CourseContent.objects.filter(
        user=second_user,
    ).count() == 1

@pytest.mark.django_db
def test_failed_index_preserves_existing_content():
    """Failed Canvas retrieval must not delete existing content."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="failed-reconciliation-student",
    )

    # Create previously indexed content for all three content types.
    for content_type in ["module", "page", "announcement"]:
        CourseContent.objects.create(
            user=user,
            canvas_course_id=42,
            canvas_content_id=101,
            course="CS 4300",
            content_type=content_type,
            title=f"Existing {content_type}",
            canvas_url="https://canvas.example.edu/courses/42",
        )

    # Simulate successful module retrieval followed by a failed
    # page retrieval. The empty module response must not cause deletion.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            return_value=[],
        ),
        patch(
            "courses.sync.list_course_pages",
            side_effect=CanvasAPIError("Page retrieval failed"),
        ),
        patch(
            "courses.sync.list_course_announcements",
        ) as mock_announcements,
    ):
        # Verify the failed course is reported to the caller.
        failed_courses = index_canvas_course_content(
            user=user,
            token="test-token",
            courses=[{"id": 42, "name": "CS 4300"}],
        )

        assert failed_courses == [42]

    # All previously indexed content must remain intact.
    assert CourseContent.objects.filter(user=user).count() == 3

    # Indexing should stop after the failed API request.
    mock_announcements.assert_not_called()

@pytest.mark.django_db
def test_failed_index_preserves_active_course_content():
    """Preserve failed active courses while removing inactive courses."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="failed-inactive-cleanup-student",
    )

    # Create indexed content belonging to two courses.
    for course_id in [42, 43]:
        CourseContent.objects.create(
            user=user,
            canvas_course_id=course_id,
            canvas_content_id=101,
            course=f"Course {course_id}",
            content_type="module",
            title="Existing Module",
            canvas_url=(
                f"https://canvas.example.edu/courses/{course_id}"
            ),
        )

    # Simulate Canvas reporting only course 42 as active,
    # followed by a failure retrieving its content.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            side_effect=CanvasAPIError("Module retrieval failed"),
        ),
    ):
        # Attempt indexing using the successfully retrieved course list.
        failed_courses = index_canvas_course_content(
            user=user,
            token="test-token",
            courses=[{"id": 42, "name": "Course 42"}],
        )

    # Verify the active course failure was reported.
    assert failed_courses == [42]

    # Preserve existing content for the failed active course.
    assert CourseContent.objects.filter(
        user=user,
        canvas_course_id=42,
    ).count() == 1

    # Remove content belonging to the confirmed inactive course.
    assert not CourseContent.objects.filter(
        user=user,
        canvas_course_id=43,
    ).exists()

    # Only the failed active course's content should remain.
    assert CourseContent.objects.filter(user=user).count() == 1

@pytest.mark.django_db
def test_stale_content_cleanup_respects_ownership():
    """Cleanup must not delete content from other users or courses."""

    # Create two students with independently indexed content.
    first_user = get_user_model().objects.create_user(
        username="cleanup-owner",
    )

    second_user = get_user_model().objects.create_user(
        username="cleanup-other-student",
    )

    # Create identical module IDs across users and courses.
    for user, course_id in [
        (first_user, 42),
        (first_user, 43),
        (second_user, 42),
    ]:
        CourseContent.objects.create(
            user=user,
            canvas_course_id=course_id,
            canvas_content_id=101,
            course=f"Course {course_id}",
            content_type="module",
            title="Existing Module",
            canvas_url=(
                f"https://canvas.example.edu/courses/{course_id}"
            ),
        )

    # Synchronize only the first student's course 42.
    sync_canvas_course_content(
        user=first_user,
        course={"id": 42, "name": "Course 42"},
        modules=[],
        pages=[],
        announcements=[],
        base_url="https://canvas.example.edu",
    )

    # Only the targeted student's course content should be removed.
    assert not CourseContent.objects.filter(
        user=first_user,
        canvas_course_id=42,
    ).exists()

    # Preserve the same student's other course.
    assert CourseContent.objects.filter(
        user=first_user,
        canvas_course_id=43,
    ).exists()

    # Preserve the other student's content.
    assert CourseContent.objects.filter(
        user=second_user,
        canvas_course_id=42,
    ).exists()

    assert CourseContent.objects.count() == 2

@pytest.mark.django_db
def test_index_continues_after_course_api_failure():
    """A failed course must not prevent subsequent course indexing."""

    # Create the student who owns the indexed content.
    user = get_user_model().objects.create_user(
        username="partial-index-student",
    )

    # Simulate three active Canvas courses.
    courses = [
        {"id": 42, "name": "First Course"},
        {"id": 43, "name": "Restricted Course"},
        {"id": 44, "name": "Final Course"},
    ]

    # Preserve previously indexed content for the restricted course.
    existing_content = CourseContent.objects.create(
        user=user,
        canvas_course_id=43,
        canvas_content_id=103,
        course="Restricted Course",
        content_type="module",
        title="Previously Indexed Module",
        canvas_url="https://canvas.example.edu/courses/43/modules",
    )

    # Simulate successful module retrieval for all courses.
    modules = [
        [{"id": 101, "name": "First Module"}],
        [],
        [{"id": 104, "name": "Final Module"}],
    ]

    # Simulate a Pages API failure for the second course.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            side_effect=modules,
        ) as mock_modules,
        patch(
            "courses.sync.list_course_pages",
            side_effect=[
                [],
                CanvasAPIError("Pages access forbidden"),
                [],
            ],
        ) as mock_pages,
        patch(
            "courses.sync.list_course_announcements",
            return_value=[],
        ),
    ):
        failed_courses = index_canvas_course_content(
            user=user,
            token="test-token",
            courses=courses,
        )

    # Verify all three courses were attempted.
    assert mock_modules.call_count == 3
    assert mock_pages.call_count == 3

    # Verify the first course was indexed successfully.
    assert CourseContent.objects.filter(
        user=user,
        canvas_course_id=42,
        title="First Module",
    ).exists()

    # Verify the failed course retained its previous content.
    assert CourseContent.objects.filter(
        pk=existing_content.pk,
    ).exists()

    # Verify indexing continued to the final course.
    assert CourseContent.objects.filter(
        user=user,
        canvas_course_id=44,
        title="Final Module",
    ).exists()

    # Report which courses could not be indexed.
    assert failed_courses == [43]

@pytest.mark.django_db
def test_index_propagates_authentication_failure():
    """Expired credentials must stop indexing and reach the caller."""

    # Create the student and two active courses.
    user = get_user_model().objects.create_user(
        username="authentication-failure-student",
    )

    courses = [
        {"id": 42, "name": "First Course"},
        {"id": 43, "name": "Second Course"},
    ]

    # Simulate an expired Canvas token during retrieval.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            side_effect=CanvasAuthenticationError("Expired token"),
        ) as mock_modules,
        patch(
            "courses.sync.list_course_pages",
        ) as mock_pages,
    ):
        # Authentication failures must not be treated as
        # ordinary per-course API failures.
        with pytest.raises(CanvasAuthenticationError):
            index_canvas_course_content(
                user=user,
                token="test-token",
                courses=courses,
            )

    # No additional courses or content should be requested.
    mock_modules.assert_called_once()
    mock_pages.assert_not_called()

@pytest.mark.django_db
def test_index_propagates_unexpected_sync_failure():
    """Unexpected synchronization failures must not be suppressed."""

    # Create the student and active course.
    user = get_user_model().objects.create_user(
        username="unexpected-sync-failure-student",
    )

    courses = [{"id": 42, "name": "CS 4300"}]

    # Simulate successful API retrieval but failed synchronization.
    with (
        patch(
            "courses.sync.canvas_base_url",
            return_value="https://canvas.example.edu",
        ),
        patch(
            "courses.sync.list_course_modules",
            return_value=[],
        ),
        patch(
            "courses.sync.list_course_pages",
            return_value=[],
        ),
        patch(
            "courses.sync.list_course_announcements",
            return_value=[],
        ),
        patch(
            "courses.sync.sync_canvas_course_content",
            side_effect=RuntimeError("Synchronization failed"),
        ),
    ):
        # Unexpected errors must propagate to the caller.
        with pytest.raises(
            RuntimeError,
            match="Synchronization failed",
        ):
            index_canvas_course_content(
                user=user,
                token="test-token",
                courses=courses,
            )

@pytest.mark.django_db
def test_partial_course_indexing_is_cached(settings):
    """Partial indexing should be cached with failed course information."""

    # Enable the project's functional in-memory cache.
    settings.CACHES = settings.LOCMEM_CACHE
    cache.clear()

    # Create the student and Canvas connection.
    user = get_user_model().objects.create_user(
        username="partial-cache-student",
    )

    connection = CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
    )

    courses = [
        {"id": 42, "name": "Accessible Course"},
        {"id": 43, "name": "Restricted Course"},
    ]

    # Simulate a completed indexing run with one failed course.
    with patch(
        "courses.sync.index_canvas_course_content",
        return_value=[43],
    ) as mock_index:

        # The first call should perform indexing.
        first_result = index_canvas_course_content_if_needed(
            user=user,
            token="test-token",
            courses=courses,
            connection=connection,
        )

        # The second call should reuse the cached result.
        second_result = index_canvas_course_content_if_needed(
            user=user,
            token="test-token",
            courses=courses,
            connection=connection,
        )

    # Verify the first call performed indexing.
    assert first_result == (True, [43])

    # Verify the second call skipped indexing but retained the warning.
    assert second_result == (False, [43])

    # Verify Canvas indexing was only attempted once.
    mock_index.assert_called_once()

    cache.clear()