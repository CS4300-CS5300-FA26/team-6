"""Behavior steps for the current course list."""
# pylint: disable=not-callable  # behave sets given/when/then at import; pylint sees placeholders
# pylint: disable=missing-function-docstring  # each step's decorator sentence documents it
# pylint: disable=duplicate-code  # course fixtures and Canvas setup repeat tests and other steps

from unittest.mock import Mock, patch

from behave import given, when, then
from bs4 import BeautifulSoup
from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse

from accounts.canvas_client import CanvasAPIError, CanvasAuthenticationError, list_courses
from accounts.models import CanvasConnection
from courses.test_hub_helpers import (
    HUB_NOW,
    active_hub_courses,
    course_links,
    excluded_hub_courses,
    hub_cache_clock,
    hub_course,
    hub_day_groups,
    hub_week_assignments,
    install_hub_canvas,
    upcoming_section,
)

CURRENT_COURSE = {
    "id": 1,
    "name": "Operating Systems I",
    "term": {"end_at": "2099-01-01T00:00:00Z"},
}
ENDED_COURSE = {
    "id": 2,
    "name": "Programming with UNIX",
    "term": {"end_at": "2000-01-01T00:00:00Z"},
}


def connect_student(context):
    """Sign in a student with a saved Canvas connection and fake Canvas courses."""
    configured = override_settings(
        CANVAS_BASE_URL="https://canvas.example.edu",
        CANVAS_TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    )
    configured.enable()
    context.add_cleanup(configured.disable)
    user = get_user_model().objects.create_user(username="course-student")
    context.connection = CanvasConnection(user=user, canvas_url="https://canvas.example.edu")
    context.connection.set_token("fake-behave-canvas-token")
    context.connection.save()
    context.client = Client()
    context.client.force_login(user)
    context.canvas_courses = Mock(return_value=[])
    patcher = patch("courses.views.list_courses", context.canvas_courses)
    patcher.start()
    context.add_cleanup(patcher.stop)


@given("my Canvas account is connected")
def step_canvas_connected(context):
    connect_student(context)


@given("I am enrolled in a course this semester and a course from a past semester")
def step_current_and_past_course(context):
    context.canvas_courses.return_value = [CURRENT_COURSE, ENDED_COURSE]


@given("I have no current courses")
def step_no_current_courses(context):
    context.canvas_courses.return_value = [ENDED_COURSE]


@given("my Canvas account is not connected")
def step_canvas_not_connected(context):
    connect_student(context)
    context.connection.delete()


@given("my Canvas connection has expired")
def step_canvas_connection_expired(context):
    connect_student(context)
    context.canvas_courses.side_effect = CanvasAuthenticationError("Rejected")


@given("Canvas is down")
def step_canvas_down(context):
    connect_student(context)
    context.canvas_courses.side_effect = CanvasAPIError("Down")


@when("I open Courses from the sidebar")
def step_open_courses_from_sidebar(context):
    url = reverse("course_list")
    context.response = context.client.get(url)
    assert f'href="{url}"' in context.response.content.decode()  # sidebar links here


@when("I open Courses")
def step_open_courses(context):
    context.response = context.client.get(reverse("course_list"))


@then("I see this semester's course")
def step_see_current_course(context):
    assert CURRENT_COURSE["name"] in context.response.content.decode()


@then("I don't see the past semester's course")
def step_not_see_past_course(context):
    assert ENDED_COURSE["name"] not in context.response.content.decode()


# Course page with syllabus

FORMATTED_SYLLABUS = (
    "<h4>Grading</h4><ul><li>Quizzes 10%</li></ul><table><tr><td>Week 1</td></tr></table>"
)
FILE_SYLLABUS = (
    '<p>Syllabus: <a class="instructure_file_link" title="syllabus.pdf" '
    'href="https://canvas.example.edu/courses/1/files/9?wrap=1">syllabus.pdf</a></p>'
)
SCRIPT_SYLLABUS = "<p>Grading policy</p><script>alert('x')</script>"


def course_with_syllabus(context, syllabus):
    """A connected student enrolled in one current course whose syllabus Canvas returns."""
    connect_student(context)
    context.canvas_courses.return_value = [CURRENT_COURSE]
    context.canvas_grade = Mock(return_value={"enrollments": []})
    for target, fake in (
        ("courses.views.list_all_assignments", Mock(return_value=[])),
        ("courses.views.get_course_syllabus", Mock(return_value=syllabus)),
        ("courses.views.get_course_grade", context.canvas_grade),
    ):
        patcher = patch(target, fake)
        patcher.start()
        context.add_cleanup(patcher.stop)


def page(context):
    return context.response.content.decode()


@given("my course has a syllabus with headings, lists, and tables")
def step_formatted_syllabus(context):
    course_with_syllabus(context, FORMATTED_SYLLABUS)


@given("my course syllabus links to a file in Canvas")
def step_file_syllabus(context):
    course_with_syllabus(context, FILE_SYLLABUS)


@given("my course has no syllabus in Canvas")
def step_no_syllabus(context):
    course_with_syllabus(context, None)


@given("my course has a blank syllabus")
def step_blank_syllabus(context):
    course_with_syllabus(context, "<p>&nbsp;</p>")


@given("a course syllabus in Canvas contains a script")
def step_script_syllabus(context):
    course_with_syllabus(context, SCRIPT_SYLLABUS)


@given("I am not enrolled in that course")
def step_not_enrolled(context):
    course_with_syllabus(context, FORMATTED_SYLLABUS)
    context.course_id = 999


@when("I select that course from my course list")
def step_select_course(context):
    url = reverse("course_detail", args=[CURRENT_COURSE["id"]])
    assert f'href="{url}"' in context.client.get(reverse("course_list")).content.decode()
    context.response = context.client.get(url)


@when("I open that course")
def step_open_course(context):
    course_id = getattr(context, "course_id", CURRENT_COURSE["id"])
    context.response = context.client.get(reverse("course_detail", args=[course_id]))


@then("I see a page titled with the course name")
def step_course_title(context):
    assert f"<h1>{CURRENT_COURSE['name']}</h1>" in page(context)


@then("I see the syllabus with its headings, lists, and tables")
def step_formatted_syllabus_shown(context):
    for part in ("<h4>Grading</h4>", "<li>Quizzes 10%</li>", "<td>Week 1</td>"):
        assert part in page(context)


@then("I can go back to my course list")
def step_back_link(context):
    links = BeautifulSoup(page(context), "html.parser")
    back = links.find("a", href=reverse("course_list"), string="← All courses")
    assert back, "no link back to the course list"


@then("I see the file's name")
def step_file_name(context):
    assert "syllabus.pdf" in page(context)


@then("nothing on the page takes me to Canvas")
def step_no_canvas_links(context):
    assert 'href="https://canvas.example.edu' not in page(context)


@then("I see the syllabus text")
def step_syllabus_text(context):
    assert "Grading policy" in page(context)


@then("the script does not run")
def step_script_removed(context):
    assert "alert(" not in page(context)  # the sidebar has its own <script>, so check the payload


@then("my browser is told to run only scripts that Canvas+ serves itself")
def step_csp_blocks_inline_script(context):
    policy = context.response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "script-src" not in policy
    assert "unsafe-inline" not in policy and "unsafe-eval" not in policy
    scripts = BeautifulSoup(page(context), "html.parser").find_all("script")
    assert scripts and all(script.get("src") for script in scripts)


# Issue #137: Course Hub tabs, cache reuse and the Option A upcoming list.

@given("I am a connected Course Hub student")
def step_hub_student(context):
    connect_student(context)
    # Keep the existing connection setup but exercise the real Canvas client
    # against a fake HTTP service, including its active-student query filters.
    context.canvas_courses.side_effect = list_courses
    context.hub_active = active_hub_courses()
    context.hub_excluded = excluded_hub_courses()
    context.hub_canvas = install_hub_canvas(
        context.add_cleanup, context.hub_active + context.hub_excluded,
    )


@given("Canvas fails to load the assignments")
def step_hub_assignments_unavailable(context):
    patcher = patch(
        "courses.views.list_upcoming_assignments",
        side_effect=CanvasAPIError("down"),
    )
    patcher.start()
    context.add_cleanup(patcher.stop)


@given("Canvas also has ended, concluded, invited, and teacher courses")
def step_hub_excluded_courses(context):
    assert all(course in context.hub_canvas.courses for course in context.hub_excluded)


@given("every course has distinct upcoming assignments")
def step_hub_assignments(context):
    titles = [assignment["name"] for assignments in context.hub_canvas.assignments.values()
              for assignment in assignments]
    assert len(titles) == len(context.hub_canvas.courses)
    assert len(set(titles)) == len(titles)


@given("I have zero active Course Hub courses")
def step_hub_zero_courses(context):
    context.hub_canvas.courses = context.hub_excluded


@given("I have twenty-one active Course Hub courses")
def step_hub_twenty_one_courses(context):
    context.hub_canvas.courses = [
        hub_course(50000 + index, f"CS {index}", f"Course {index}") for index in range(21)
    ]


@when("I open the Course Hub dashboard")
def step_open_hub(context):
    context.response = context.client.get(reverse("course_list"))
    assert context.response.status_code == 200


@then("I see exactly these Course Hub tabs")
def step_hub_tabs(context):
    links = course_links(context.response, context.hub_canvas.courses)
    actual = [link.get_text(strip=True) for link in links]
    expected = [row["course_code"] for row in context.table]
    assert sorted(actual) == sorted(expected), (actual, expected)


@then("the excluded courses have no dashboard entry")
def step_hub_excluded_entries(context):
    assert not course_links(context.response, context.hub_excluded)
    for course in context.hub_excluded:
        assert course["name"] not in page(context)
        assert course["course_code"] not in page(context)


@then("opening any excluded course shows Course not found")
def step_hub_excluded_pages(context):
    for course in context.hub_excluded:
        response = context.client.get(reverse("course_detail", args=[course["id"]]))
        assert response.status_code == 404
        assert "Course not found" in response.content.decode()


@then("each short-code tab links to its Canvas course ID and opens its matching heading")
def step_hub_destinations(context):
    links = course_links(context.response, context.hub_canvas.courses)
    for course in context.hub_active:
        matching = [link for link in links if link.get_text(strip=True) == course["course_code"]]
        assert len(matching) == 1, f"Expected one tab for {course['course_code']}"
        assert matching[0]["href"] == reverse("course_detail", args=[course["id"]])
        response = context.client.get(matching[0]["href"])
        assert response.status_code == 200
        heading = BeautifulSoup(response.content, "html.parser").select_one("main h1")
        assert heading is not None
        assert heading.get_text(strip=True) == course["name"]


@when("I visit each active course page")
def step_hub_visit_course_pages(context):
    context.hub_pages = {
        course["id"]: context.client.get(reverse("course_detail", args=[course["id"]]))
        for course in context.hub_active
    }


@then("each page shows only that course's upcoming assignments")
def step_hub_course_assignments(context):
    for course_id, response in context.hub_pages.items():
        assert response.status_code == 200
        for owner_id, assignments in context.hub_canvas.assignments.items():
            for assignment in assignments:
                assert (assignment["name"] in response.content.decode()) == (owner_id == course_id)


@then("I see upcoming assignments from every active course only")
def step_hub_all_assignments(context):
    active_ids = {course["id"] for course in context.hub_active}
    for owner_id, assignments in context.hub_canvas.assignments.items():
        for assignment in assignments:
            assert (assignment["name"] in page(context)) == (owner_id in active_ids)


@then("the Course Hub shows No current courses found and no course tabs")
def step_hub_empty_message(context):
    assert "No current courses found" in page(context)
    assert not course_links(context.response, context.hub_canvas.courses)


@then("I see exactly twenty distinct course tabs")
def step_hub_tab_cap(context):
    links = course_links(context.response, context.hub_canvas.courses)
    assert len(links) == 20, f"Expected 20 course tabs, got {len(links)}"
    assert len({link["href"] for link in links}) == 20


@given("Course Hub course caching is enabled")
def step_hub_cache_enabled(context):
    configured = override_settings(CACHES=settings.LOCMEM_CACHE)
    configured.enable()
    context.add_cleanup(configured.disable)
    cache.clear()
    context.add_cleanup(cache.clear)
    context.hub_cache_key = (
        f"canvas-courses:{context.connection.pk}:{context.connection.updated_at.timestamp()}"
    )
    context.hub_clock = hub_cache_clock(context.add_cleanup)


@given("my courses are already cached under the assignments-page key")
def step_hub_cache_seeded(context):
    cache.set(context.hub_cache_key, context.hub_active, 3600)


@when("I reopen the Course Hub just before an hour has passed")
def step_hub_cache_within_hour(context):
    context.hub_clock.return_value += 3599
    step_open_hub(context)


@then("Canvas has been asked for courses only once")
def step_hub_one_course_call(context):
    assert context.hub_canvas.course_calls == 1, context.hub_canvas.course_calls


@then("the courses are stored under the shared course-list cache key")
def step_hub_shared_cache_key(context):
    assert cache.get(context.hub_cache_key) is not None


@when("I reopen the Course Hub after the hour has passed")
def step_hub_cache_expired(context):
    context.hub_clock.return_value += 2
    step_open_hub(context)


@then("Canvas has been asked for courses twice")
def step_hub_two_course_calls(context):
    assert context.hub_canvas.course_calls == 2, context.hub_canvas.course_calls


@then("Canvas has not been asked for courses")
def step_hub_no_course_call(context):
    assert context.hub_canvas.course_calls == 0, context.hub_canvas.course_calls


@given("it is Wednesday, November 11 at 5:00 PM in Denver")
def step_hub_clock(context):
    configured = override_settings(TIME_ZONE="America/Denver")
    configured.enable()
    context.add_cleanup(configured.disable)
    clock = patch("django.utils.timezone.now", return_value=HUB_NOW)
    clock.start()
    context.add_cleanup(clock.stop)


@given("my active courses have work due this week and one overdue assignment")
def step_hub_week(context):
    context.hub_canvas.courses = context.hub_active
    context.hub_canvas.assignments = hub_week_assignments(context.hub_active)


@then('the upcoming list reads "{scope}"')
def step_hub_scope(context, scope):
    section = upcoming_section(context.response)
    assert section.find("h2").get_text(strip=True) == "Upcoming assignments"
    assert scope in section.get_text(" ", strip=True)


@then("I see this week's work grouped by due day")
def step_hub_day_groups(context):
    expected = []
    for row in context.table:
        card = (row["course_code"], row["title"], row["course_name"], row["due"])
        if expected and expected[-1][0] == row["day"]:
            expected[-1][1].append(card)
        else:
            expected.append((row["day"], [card]))
    actual = hub_day_groups(context.response)
    assert actual == expected, (actual, expected)


@then("I don't see \"{title}\" on the dashboard")
def step_hub_absent(context, title):
    assert title not in page(context)


@then('the dashboard links to the assignments page with "{text}"')
def step_hub_view_all(context, text):
    link = upcoming_section(context.response).find("a", href=reverse("assignment_list"))
    assert link is not None, "No link to the assignments page in the upcoming list"
    assert link.get_text(strip=True) == text, link.get_text(strip=True)




# Syllabus files

WORD_SYLLABUS = (
    '<p>Notes: <a class="instructure_file_link" title="notes.docx" '
    'href="https://canvas.example.edu/courses/1/files/10?wrap=1">notes.docx</a></p>'
)


def course_with_file(context, syllabus, file_id, size=184910, error=None):
    """A course whose syllabus links one file, with Canvas's file requests faked."""
    course_with_syllabus(context, syllabus)
    context.file_url = reverse("course_file", args=[CURRENT_COURSE["id"], file_id])
    info = {"name": "syllabus.pdf" if file_id == 9 else "notes.docx", "size": size, "url": "x"}
    context.canvas_file = Mock(return_value=info, side_effect=error)
    opened = Mock()
    opened.iter_content.return_value = [b"file bytes"]
    for target, fake in (
        ("courses.views.get_course_file", context.canvas_file),
        ("courses.views.download_course_file", Mock(return_value=b"%PDF-1.7 pages")),
        ("courses.views.open_course_file", Mock(return_value=opened)),
    ):
        patcher = patch(target, fake)
        patcher.start()
        context.add_cleanup(patcher.stop)


def download(context):
    """Follow a file's download link the way a student's browser would."""
    response = context.client.get(context.file_url + "?download=1")
    assert response["Content-Disposition"].startswith("attachment")
    return response


@given("my course syllabus links to a PDF in Canvas")
def step_pdf_in_syllabus(context):
    course_with_file(context, FILE_SYLLABUS, 9)


@given("my course syllabus links to a Word file in Canvas")
def step_word_file_in_syllabus(context):
    course_with_file(context, WORD_SYLLABUS, 10)


@given("my course syllabus links to a PDF over 25 MB")
def step_large_pdf_in_syllabus(context):
    course_with_file(context, FILE_SYLLABUS, 9, size=26 * 1024 * 1024)


@given("a linked file was deleted, is locked by my professor, or Canvas is down")
def step_file_cant_be_loaded(context):
    course_with_file(context, FILE_SYLLABUS, 9, error=CanvasAPIError("Locked"))


@given("a file belongs to a course not in my current list")
def step_file_from_another_course(context):
    course_with_file(context, FILE_SYLLABUS, 9)
    context.file_url = reverse("course_file", args=[999, 9])


@when("I open that course and expand the file")
@when("I expand the file")
def step_expand_file(context):
    # Opening the dropdown makes the browser load the viewer's address, so load it the same way.
    context.course_page = context.client.get(
        reverse("course_detail", args=[CURRENT_COURSE["id"]])
    ).content.decode()
    assert f'<iframe src="{context.file_url}"' in context.course_page
    context.response = context.client.get(context.file_url)


@when("I try to open it")
def step_try_to_open_file(context):
    context.response = context.client.get(context.file_url)


@when("I try to download it")
def step_try_to_download_file(context):
    context.response = context.client.get(context.file_url + "?download=1")


@then("I see the PDF on the course page")
def step_pdf_shown(context):
    assert context.response["Content-Type"] == "application/pdf"
    assert context.response["X-Frame-Options"] == "SAMEORIGIN"


@then("I can download the Word file from the syllabus")
def step_word_file_download_link(context):
    assert f'href="{context.file_url}?download=1"' in page(context)


@then("downloading it doesn't take me to Canvas")
def step_word_download_stays_in_canvas_plus(context):
    assert 'href="https://canvas.example.edu' not in page(context)
    assert download(context)["Content-Disposition"] == 'attachment; filename="notes.docx"'


@then("I can download it without going to Canvas")
def step_download_from_viewer(context):
    assert 'href="?download=1"' in page(context)
    download(context)


@then("the rest of the course page still shows")
def step_course_page_still_shows(context):
    assert f"<h1>{CURRENT_COURSE['name']}</h1>" in context.course_page
    assert "Syllabus:" in context.course_page


@then("I can go back to the course")
def step_back_to_course(context):
    course_url = reverse("course_detail", args=[CURRENT_COURSE["id"]])
    links = BeautifulSoup(page(context), "html.parser")
    assert links.find("a", href=course_url, string="← Back to course"), "no link back to the course"


@then("Canvas is never asked for it")
def step_file_never_requested(context):
    context.canvas_file.assert_not_called()
