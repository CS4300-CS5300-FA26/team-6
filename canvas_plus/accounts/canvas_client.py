"""Read enrolled courses and assignments from Canvas without exposing tokens."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import partial
from urllib.parse import urljoin, urlsplit

import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables

MAX_COURSE_PAGES = 100
# Matches requests' default pool of 10 connections per host; Canvas throttles more parallelism.
MAX_CONCURRENT_REQUESTS = 10
MAX_FILE_BYTES = 25 * 1024 * 1024
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
MAX_FILE_REDIRECTS = 5
# Where Canvas sends file downloads (traced from UCCS Canvas): user content, then
# Instructure's file service and its CDN. Any other redirect target is refused.
FILE_STORAGE_DOMAINS = ("canvas-user-content.com", "inscloudgate.net")
# Sanity limits for grade data; room for extra credit (12/10) but nothing absurd.
MAX_ASSIGNMENT_POINTS = 10_000
MAX_GROUP_WEIGHT = 1000

class CanvasAPIError(Exception):
    """Canvas could not provide a usable response; credentials may still be valid."""


class CanvasAuthenticationError(CanvasAPIError):
    """Canvas rejected the supplied access token."""


class CanvasFileTooLarge(CanvasAPIError):
    """A Canvas file is bigger than Canvas+ will load."""


def canvas_origin(url):
    """Reject credential-bearing URLs and compare effective scheme/host/port."""
    parsed = urlsplit(url)
    if (parsed.scheme not in {"https", "http"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None or parsed.fragment):
        raise ValueError("Invalid Canvas URL")
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def canvas_base_url():
    """Require a configured HTTPS origin; permit HTTP only for loopback testing."""
    base_url = settings.CANVAS_BASE_URL.rstrip("/")
    try:
        origin = canvas_origin(base_url)
        parsed = urlsplit(base_url)
        if parsed.path or parsed.query:
            raise ValueError("Canvas base URL must contain only the origin")
        if origin[0] != "https" and origin[1] not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Canvas requires HTTPS")
    except ValueError:
        raise ImproperlyConfigured(
            "Configure CANVAS_BASE_URL with your school's HTTPS origin."
        ) from None
    return base_url


def _validate_pagination_url(next_url, base_url, visited):
    """Reject unsafe, repeated, or excessive same-origin pagination links."""
    try:
        safe_origin = canvas_origin(next_url) == canvas_origin(base_url)
    except ValueError:
        safe_origin = False
    if not safe_origin or next_url in visited or len(visited) >= MAX_COURSE_PAGES:
        raise CanvasAPIError("Canvas returned an unsafe or repeated pagination link.")


@sensitive_variables("token", "response")
def _get_json(url, token, params, failure_message, session):
    """Request one Canvas URL and return its JSON and response, with shared error handling."""
    try:
        # requests.get and Session.get share a signature; a session reuses connections.
        response = (session or requests).get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            timeout=10,
            allow_redirects=False,
        )
    except requests.RequestException:
        raise CanvasAPIError("Canvas is temporarily unavailable. Please try again.") from None
    # Canvas uses an authentication challenge to distinguish revoked tokens
    # from resource permission failures, which must preserve the connection.
    if response.status_code == 401 and "WWW-Authenticate" in response.headers:
        raise CanvasAuthenticationError("Canvas rejected the token.")
    if response.status_code != 200:
        raise CanvasAPIError(failure_message)
    try:
        return response.json(), response
    except ValueError:
        raise CanvasAPIError(
            "Canvas returned an unreadable response. Please try again."
        ) from None


@sensitive_variables("token", "response")
# pylint: disable-next=too-many-arguments,too-many-positional-arguments  # each is a distinct request input
def _fetch_page(next_url, token, params, failure_message, invalid_response_message, session):
    """Fetch a JSON list page and its next link with shared Canvas error handling."""
    page, response = _get_json(next_url, token, params, failure_message, session)
    if not isinstance(page, list):
        raise CanvasAPIError(invalid_response_message)
    return page, response.links.get("next", {}).get("url")


@sensitive_variables("token")
def list_courses(token, session=None):
    """Return all active student courses, following same-origin pagination only."""
    base_url = canvas_base_url()
    courses = []
    next_url = f"{base_url}/api/v1/courses"
    params = {
        "enrollment_type": "student",
        "enrollment_state": "active",
        "per_page": 100,
        "include[]": "term",
    }
    visited = set()


    while next_url:
        _validate_pagination_url(next_url, base_url, visited)
        visited.add(next_url)
        page, next_url = _fetch_page(
            next_url,
            token,
            params,
            "Canvas could not load your courses. Please try again.",
            "Canvas returned unexpected course data. Please try again.",
            session,
        )
        if any(
            not isinstance(course, dict) or not isinstance(course.get("name"), str)
            for course in page
        ):
            raise CanvasAPIError("Canvas returned unexpected course data. Please try again.")
        courses.extend(page)

        params = None

    return courses

@sensitive_variables("token")
def list_course_modules(token, course_id, session=None):
    """Return all modules in a Canvas course using safe pagination."""

    # Build the Canvas API endpoint for the requested course.
    base_url = canvas_base_url()
    next_url = f"{base_url}/api/v1/courses/{course_id}/modules"

    # Request up to 100 modules per API response.
    params = {"per_page": 100}

    # Store retrieved modules and track visited pagination URLs.
    modules = []
    visited = set()

    while next_url:
        # Prevent unsafe, repeated, or excessive pagination requests.
        _validate_pagination_url(next_url, base_url, visited)
        visited.add(next_url)

        # Retrieve the next page using the shared Canvas API client.
        page, next_url = _fetch_page(
            next_url,
            token,
            params,
            "Canvas could not load course modules. Please try again.",
            "Canvas returned unexpected module data. Please try again.",
            session,
        )

        # Validate each module before accepting external Canvas data.
        for module in page:
            if (
                not isinstance(module, dict)
                or not _readable_id(module.get("id"))
                or module["id"] <= 0
                or not isinstance(module.get("name"), str)
            ):
                raise CanvasAPIError(
                    "Canvas returned unexpected module data. Please try again."
                )

            # Only retain the fields required for module search.
            modules.append(
                {
                    "id": module["id"],
                    "name": module["name"],
                }
            )

        # Subsequent pagination URLs already contain their query parameters.
        params = None

    return modules

@sensitive_variables("token")
def list_course_pages(token, course_id, session=None):
    """Return published Canvas course pages with their body content."""

    # Build the Canvas API endpoint for the requested course.
    base_url = canvas_base_url()
    next_url = f"{base_url}/api/v1/courses/{course_id}/pages"

    # Request published pages, including their searchable body content.
    params = {
        "per_page": 100,
        "include[]": "body",
        "published": True,
    }

    # Store retrieved pages and track visited pagination URLs.
    pages = []
    visited = set()

    while next_url:
        # Prevent unsafe, repeated, or excessive pagination requests.
        _validate_pagination_url(next_url, base_url, visited)
        visited.add(next_url)

        # Retrieve the next page using the shared Canvas API client.
        page, next_url = _fetch_page(
            next_url,
            token,
            params,
            "Canvas could not load course pages. Please try again.",
            "Canvas returned unexpected page data. Please try again.",
            session,
        )

        # Validate each Canvas page before accepting external data.
        for item in page:
            # Verify the response contains a dictionary.
            if not isinstance(item, dict):
                raise CanvasAPIError(
                    "Canvas returned unexpected page data. Please try again."
                )

            # Validate the page identifier.
            if (
                not _readable_id(item.get("page_id"))
                or item["page_id"] <= 0
            ):
                raise CanvasAPIError(
                    "Canvas returned unexpected page data. Please try again."
                )

            # Validate the searchable fields and page URL.
            if (
                not isinstance(item.get("url"), str)
                or not item["url"].strip()
                or not isinstance(item.get("title"), str)
                or not _optional(item.get("body"), str)
            ):
                raise CanvasAPIError(
                    "Canvas returned unexpected page data. Please try again."
                )

            # Retain only the fields needed for local keyword search
            # and constructing a direct link to the Canvas page.
            pages.append(
                {
                    "page_id": item["page_id"],
                    "url": item["url"],
                    "title": item["title"],
                    "body": item.get("body"),
                }
            )

        # Subsequent pagination URLs contain their own parameters.
        params = None

    return pages

@sensitive_variables("token")
def list_course_announcements(token, course_id, session=None):
    """Return active announcements belonging to a Canvas course."""

    # Build the Canvas announcements API endpoint.
    base_url = canvas_base_url()
    next_url = f"{base_url}/api/v1/announcements"
    context_code = f"course_{course_id}"

    # Request active announcements across the full historical date range
    # rather than relying on Canvas's default recent-announcement window.
    params = {
        "context_codes[]": context_code,
        "active_only": True,
        "start_date": "1970-01-01",
        "end_date": datetime.now(timezone.utc).isoformat(),
        "per_page": 100,
    }

    # Store retrieved announcements and track pagination URLs.
    announcements = []
    visited = set()

    while next_url:
        # Prevent unsafe, repeated, or excessive pagination requests.
        _validate_pagination_url(next_url, base_url, visited)
        visited.add(next_url)

        # Retrieve the next page using the shared Canvas API client.
        page, next_url = _fetch_page(
            next_url,
            token,
            params,
            "Canvas could not load course announcements. Please try again.",
            "Canvas returned unexpected announcement data. Please try again.",
            session,
        )

        # Validate each announcement before accepting external Canvas data.
        for item in page:
            # Verify the response contains a dictionary.
            if not isinstance(item, dict):
                raise CanvasAPIError(
                    "Canvas returned unexpected announcement data. Please try again."
                )

            # Validate the announcement identifier.
            if (
                not _readable_id(item.get("id"))
                or item["id"] <= 0
            ):
                raise CanvasAPIError(
                    "Canvas returned unexpected announcement data. Please try again."
                )

            # Validate searchable fields, course ownership, and URL type.
            if (
                not isinstance(item.get("title"), str)
                or not _optional(item.get("message"), str)
                or item.get("context_code") != context_code
                or not isinstance(item.get("html_url"), str)
            ):
                raise CanvasAPIError(
                    "Canvas returned unexpected announcement data. Please try again."
                )

            # Ensure the announcement link points to the configured
            # Canvas host rather than an unrelated external website.
            try:
                valid_url = (
                    canvas_origin(item["html_url"])
                    == canvas_origin(base_url)
                )
            except ValueError:
                valid_url = False

            if not valid_url:
                raise CanvasAPIError(
                    "Canvas returned an invalid announcement URL."
                )

            # Retain only the fields required for keyword search
            # and linking directly to the announcement in Canvas.
            announcements.append(
                {
                    "id": item["id"],
                    "title": item["title"],
                    "message": item.get("message"),
                    "html_url": item["html_url"],
                }
            )

        # Subsequent pagination URLs contain their own parameters.
        params = None

    return announcements

@sensitive_variables("token")
def get_course_syllabus(token, course_id, session=None):
    """Return one course's syllabus HTML, or None when it has none."""
    course, _ = _get_json(
        f"{canvas_base_url()}/api/v1/courses/{course_id}",
        token,
        {"include[]": "syllabus_body"},
        "Canvas could not load this course. Please try again.",
        session,
    )
    if not isinstance(course, dict):
        raise CanvasAPIError("Canvas returned unexpected course data. Please try again.")
    syllabus = course.get("syllabus_body")
    if syllabus is not None and not isinstance(syllabus, str):
        raise CanvasAPIError("Canvas returned unexpected course data. Please try again.")
    return syllabus


def _readable_score(score):
    """True when a current score is absent or a percentage from 0 to 1000 (not True or False).

    Extra credit can push a score past 100, but never near 1000. The range check also
    rejects NaN, infinity, and integers too large to convert, without converting them.
    """
    if score is None:
        return True
    return isinstance(score, (int, float)) and not isinstance(score, bool) and 0 <= score <= 1000


def _readable_enrollment(enrollment):
    """True when an enrollment's current score is readable and its letter is text or absent."""
    if not isinstance(enrollment, dict):
        return False
    letter = enrollment.get("computed_current_grade")
    return (_readable_score(enrollment.get("computed_current_score"))
            and (letter is None or isinstance(letter, str)))


def _readable_grade_course(course):
    """True when the hidden-totals and weights flags are true, false, or absent, and every
    enrollment reads."""
    if not isinstance(course, dict):
        return False
    enrollments = course.get("enrollments", [])
    return (isinstance(course.get("hide_final_grades", False), bool)
            and isinstance(course.get("apply_assignment_group_weights", False), bool)
            and isinstance(enrollments, list)
            and all(map(_readable_enrollment, enrollments)))


@sensitive_variables("token")
def get_course_grade(token, course_id, session=None):
    """Return one course with my enrollments' current scores and whether totals are hidden."""
    course, _ = _get_json(
        f"{canvas_base_url()}/api/v1/courses/{course_id}",
        token,
        {"include[]": "total_scores"},
        "Canvas could not load your grade. Please try again.",
        session,
    )
    if not _readable_grade_course(course):
        raise CanvasAPIError("Canvas returned unexpected grade data. Please try again.")
    return course


def _readable_number(value, highest):
    """True for a real number from 0 to highest (not True or False).

    The range check also rejects NaN, infinity, and integers too large to convert.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= highest


def _optional(value, kind):
    """True when a field is absent or null, or has the expected type.

    Canvas sends unset flags as null (an ordinary submission's "excused" is null).
    """
    return value is None or isinstance(value, kind)


def _readable_id(value):
    """True for a Canvas id: a whole number, not True or False."""
    return isinstance(value, int) and not isinstance(value, bool)


def _readable_submission(submission):
    """True when my submission is absent, or has a readable score and excused flag."""
    if submission is None:
        return True
    if not isinstance(submission, dict):
        return False
    score = submission.get("score")
    return ((score is None or _readable_number(score, MAX_ASSIGNMENT_POINTS))
            and _optional(submission.get("excused"), bool))


def _readable_assignment(assignment):
    """True when an assignment's id, name, points, flags, and my submission all read."""
    if not isinstance(assignment, dict):
        return False
    points = assignment.get("points_possible")
    return (_readable_id(assignment.get("id"))
            and isinstance(assignment.get("name"), str)
            and (points is None or _readable_number(points, MAX_ASSIGNMENT_POINTS))
            and _optional(assignment.get("omit_from_final_grade"), bool)
            and _optional(assignment.get("grading_type"), str)
            and _readable_submission(assignment.get("submission")))


def _readable_rules(rules):
    """True when drop rules are absent, or each drop count is a whole number."""
    if rules is None:
        return True
    return isinstance(rules, dict) and all(
        _readable_id(rules[key]) and _readable_number(rules[key], MAX_GROUP_WEIGHT)
        for key in ("drop_lowest", "drop_highest") if key in rules
    )


def _readable_group(group):
    """True when a category's id, name, weight, rules, and every assignment read."""
    if not isinstance(group, dict):
        return False
    weight = group.get("group_weight")
    assignments = group.get("assignments", [])
    return (_readable_id(group.get("id"))
            and isinstance(group.get("name"), str)
            and (weight is None or _readable_number(weight, MAX_GROUP_WEIGHT))
            and _readable_rules(group.get("rules"))
            and isinstance(assignments, list)
            and all(map(_readable_assignment, assignments)))


@sensitive_variables("token")
def list_assignment_groups(token, course_id, session=None):
    """Return a course's grade categories with their assignments and my submissions."""
    base_url = canvas_base_url()
    next_url = f"{base_url}/api/v1/courses/{course_id}/assignment_groups"
    params = {"include[]": ["assignments", "submission"], "per_page": 100}
    visited = set()
    groups = []
    while next_url:
        _validate_pagination_url(next_url, base_url, visited)
        visited.add(next_url)
        page, next_url = _fetch_page(
            next_url,
            token,
            params,
            "Canvas could not load your grades. Please try again.",
            "Canvas returned unexpected grade data. Please try again.",
            session,
        )
        if not all(map(_readable_group, page)):
            raise CanvasAPIError("Canvas returned unexpected grade data. Please try again.")
        groups.extend(page)
        params = None
    return groups


@sensitive_variables("token")
def get_course_file(token, course_id, file_id):
    """Return one course file's name, size in bytes, and download address."""
    info, _ = _get_json(
        f"{canvas_base_url()}/api/v1/courses/{course_id}/files/{file_id}",
        token,
        None,
        "Canvas could not load this file. Please try again.",
        None,
    )
    if (not isinstance(info, dict) or not isinstance(info.get("display_name"), str)
            or not isinstance(info.get("url"), str)
            or isinstance(info.get("size"), bool) or not isinstance(info.get("size"), int)):
        raise CanvasAPIError("Canvas returned unexpected file data. Please try again.")
    return {"name": info["display_name"], "size": info["size"], "url": info["url"]}


def _safe_storage_url(url):
    """Allow only HTTPS addresses on our Canvas host or Instructure's file storage.

    An allowlist means a redirect can never reach a private address, however its name resolves.
    """
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme != "https" or not host:
        return False
    if host == urlsplit(canvas_base_url()).hostname:
        return True
    return any(host == domain or host.endswith(f".{domain}") for domain in FILE_STORAGE_DOMAINS)


@sensitive_variables("token")
def open_course_file(token, url):
    """Open a streaming response for a Canvas file, sending the token only to our Canvas host.

    The caller must close the response.
    """
    try:
        on_canvas = canvas_origin(url) == canvas_origin(canvas_base_url())
    except ValueError:
        on_canvas = False
    if not on_canvas:
        raise CanvasAPIError("Canvas returned an unsafe file address.")
    try:
        response = requests.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
            allow_redirects=False,
            stream=True,
        )
        for _ in range(MAX_FILE_REDIRECTS):
            if response.status_code not in REDIRECT_STATUSES:
                break
            # Canvas hands the file off to separate storage, which must never see the token.
            # Each hop is followed here, not by requests, so every address gets checked.
            url = urljoin(url, response.headers.get("Location", ""))
            response.close()
            if not _safe_storage_url(url):
                raise CanvasAPIError("Canvas returned an unsafe file address.")
            response = requests.get(url, timeout=30, allow_redirects=False, stream=True)
    except requests.RequestException:
        raise CanvasAPIError("Canvas is temporarily unavailable. Please try again.") from None
    if response.status_code != 200:
        response.close()
        raise CanvasAPIError("Canvas could not load this file. Please try again.")
    return response


@sensitive_variables("token")
def download_course_file(token, url, max_bytes=MAX_FILE_BYTES):
    """Return a Canvas file's bytes, stopping past max_bytes.

    Callers check the file's reported size first; the byte limit here is a backstop.
    """
    response = open_course_file(token, url)
    try:
        body = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            body.extend(chunk)
            if len(body) > max_bytes:
                raise CanvasFileTooLarge("This file is too large to preview.")
        return bytes(body)
    except requests.RequestException:  # the connection can also drop mid-download
        raise CanvasAPIError("Canvas is temporarily unavailable. Please try again.") from None
    finally:
        response.close()


def _validate_assignment_course(course):
    """Reject malformed course results before constructing a Canvas URL."""
    if (not isinstance(course, dict) or isinstance(course.get("id"), bool)
            or not isinstance(course.get("id"), int) or course["id"] <= 0
            or not isinstance(course.get("name"), str)):
        raise CanvasAPIError("Canvas returned unexpected course data. Please try again.")


def _normalize_assignment(assignment, course_name, course_id):
    """Validate and normalize one Canvas assignment result."""
    invalid = "Canvas returned unexpected assignment data. Please try again."
    if (not isinstance(assignment, dict)
            or isinstance(assignment.get("id"), bool)
            or not isinstance(assignment.get("id"), int)
            or assignment["id"] <= 0):
        raise CanvasAPIError(invalid)
    if (not isinstance(assignment.get("name"), str)
            or (assignment.get("due_at") is not None
                and not isinstance(assignment["due_at"], str))):
        raise CanvasAPIError(invalid)
    submission = assignment.get("submission")
    if submission is not None and not isinstance(submission, dict):
        raise CanvasAPIError(invalid)
    score = (submission or {}).get("score")
    points_possible = assignment.get("points_possible")
    for value in (score, points_possible):
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, (int, float))):
            raise CanvasAPIError(invalid)
    # Released = posted; workflow_state flips back to "submitted" on resubmission.
    if not submission or submission.get("posted_at") is None or submission.get("excused"):
        score = None
    due_date = None
    if assignment.get("due_at") is not None:
        try:
            parsed_date = datetime.fromisoformat(
                assignment["due_at"].replace("Z", "+00:00")
            )
            if parsed_date.utcoffset() is None:
                raise ValueError("Assignment due date must include a timezone.")
            due_date = parsed_date.astimezone(timezone.utc)
        except ValueError:
            raise CanvasAPIError(
                "Canvas returned an invalid assignment due date. Please try again."
            ) from None
    submitted = submission is not None and (
        submission.get("submitted_at") is not None
        or submission.get("workflow_state") == "graded"
        or submission.get("excused") is True
    )
    return {
        "canvas_assignment_id": assignment["id"],
        "canvas_course_id": course_id,
        "title": assignment["name"],
        "course_name": course_name,
        "due_date": due_date,
        "submitted": submitted,
        "score": score,
        "points_possible": points_possible,
        "description": assignment.get("description"),
    }


@sensitive_variables("token")
def _list_course_upcoming_assignments(token, course, bucket, base_url, session):
    """Fetch all (assignment, id) pairs in one bucket for a validated course."""
    next_url = f"{base_url}/api/v1/courses/{course['id']}/assignments"
    params = {"bucket": bucket, "include[]": "submission", "per_page": 100}
    visited = set()
    assignments = []
    while next_url:
        _validate_pagination_url(next_url, base_url, visited)
        visited.add(next_url)
        page, next_url = _fetch_page(
            next_url,
            token,
            params,
            "Canvas could not load upcoming assignments. Please try again.",
            "Canvas returned unexpected assignment data. Please try again.",
            session,
        )
        assignments.extend(
            (_normalize_assignment(assignment, course["name"], course["id"],), assignment.get("id"))
            for assignment in page
        )

        params = None
    return assignments


@sensitive_variables("token")
def _list_course_all_assignments(token, course, base_url, session):
    """Fetch every assignment page for one validated course without bucket filters."""
    next_url = f"{base_url}/api/v1/courses/{course['id']}/assignments"
    # Submissions carry the student's released score for the Course Hub summary.
    params = {"include[]": "submission", "per_page": 100}
    visited = set()
    assignments = []
    while next_url:
        _validate_pagination_url(next_url, base_url, visited)
        visited.add(next_url)
        page, next_url = _fetch_page(
            next_url,
            token,
            params,
            "Canvas could not load assignments. Please try again.",
            "Canvas returned unexpected assignment data. Please try again.",
            session,
        )
        assignments.extend(
            _normalize_assignment(assignment, course["name"], course["id"])
            for assignment in page
        )
        params = None
    return assignments


@sensitive_variables("token")
def list_all_assignments(token, courses, session=None):
    """Return normalized assignments across active courses, deduplicated by Canvas id."""
    base_url = canvas_base_url()
    for course in courses:
        _validate_assignment_course(course)
    with ThreadPoolExecutor(MAX_CONCURRENT_REQUESTS) as pool:
        pages = pool.map(
            partial(_list_course_all_assignments, token, base_url=base_url, session=session),
            courses,
        )
        assignments = []
        seen_ids = set()
        for page in pages:
            for assignment in page:
                assignment_id = assignment["canvas_assignment_id"]
                if assignment_id in seen_ids:
                    continue
                seen_ids.add(assignment_id)
                assignments.append(assignment)
    return assignments


@sensitive_variables("token")
def list_upcoming_assignments(token, courses, session=None):
    """Return normalized upcoming and overdue assignments with submission status."""
    base_url = canvas_base_url()
    for course in courses:
        _validate_assignment_course(course)
    buckets = ("upcoming", "overdue")
    with ThreadPoolExecutor(MAX_CONCURRENT_REQUESTS) as pool:
        # map yields in input order and re-raises the first failure in that order.
        pages = list(pool.map(
            partial(_list_course_upcoming_assignments, token, base_url=base_url, session=session),
            [course for course in courses for _ in buckets],
            buckets * len(courses),
        ))
    assignments = []
    seen_ids = set()
    for page in pages:
        for assignment, assignment_id in page:
            if assignment_id is not None:
                if assignment_id in seen_ids:
                    continue
                seen_ids.add(assignment_id)
            assignments.append(assignment)
    assignments.sort(key=lambda assignment: (
        assignment["due_date"] is None,
        assignment["due_date"],
    ))
    return assignments


def _normalize_submission(submission, course_name):
    """Validate one Canvas submission; return None when it has no published grade."""
    invalid = "Canvas returned unexpected submission data. Please try again."
    if (not isinstance(submission, dict)
            or not isinstance(submission.get("assignment"), dict)
            or not isinstance(submission["assignment"].get("name"), str)):
        raise CanvasAPIError(invalid)
    score = submission.get("score")
    if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float))):
        raise CanvasAPIError(invalid)
    if (submission.get("excused") or submission.get("posted_at") is None
            or submission.get("graded_at") is None):
        return None
    try:
        graded_at = datetime.fromisoformat(submission["graded_at"])
        if graded_at.utcoffset() is None:
            raise ValueError("Graded time must include a timezone.")
    except (TypeError, ValueError):
        raise CanvasAPIError(
            "Canvas returned an invalid graded time. Please try again."
        ) from None
    return {
        "assignment": submission["assignment"]["name"],
        "course": course_name,
        "score": None if score is None else float(score),
        "graded_at": graded_at.astimezone(timezone.utc),
    }


@sensitive_variables("token")
def _list_course_graded_submissions(token, course, graded_since, base_url, session):
    """Fetch all pages of work graded since a cutoff for one validated course."""
    next_url = f"{base_url}/api/v1/courses/{course['id']}/students/submissions"
    params = {
        "workflow_state": "graded",
        "include[]": "assignment",
        "per_page": 100,
        "graded_since": graded_since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    visited = set()
    submissions = []
    while next_url:
        _validate_pagination_url(next_url, base_url, visited)
        visited.add(next_url)
        page, next_url = _fetch_page(
            next_url,
            token,
            params,
            "Canvas could not load graded work. Please try again.",
            "Canvas returned unexpected submission data. Please try again.",
            session,
        )
        normalized = (_normalize_submission(submission, course["name"]) for submission in page)
        submissions.extend(grade for grade in normalized if grade is not None)
        params = None
    return submissions


@sensitive_variables("token")
def list_graded_submissions(token, courses, graded_since, session=None):
    """Return the student's published submissions graded since a cutoff across the courses."""
    base_url = canvas_base_url()
    for course in courses:
        _validate_assignment_course(course)
    with ThreadPoolExecutor(MAX_CONCURRENT_REQUESTS) as pool:
        pages = pool.map(
            partial(_list_course_graded_submissions, token, base_url=base_url, session=session),
            courses,
            [graded_since] * len(courses),
        )
        return [submission for page in pages for submission in page]
