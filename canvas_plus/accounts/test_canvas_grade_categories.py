"""Canvas HTTP boundary tests for grade categories; no request reaches Canvas."""

from unittest.mock import Mock, patch

import pytest

from .canvas_client import CanvasAPIError, list_assignment_groups

GROUPS_URL = "https://canvas.example.edu/api/v1/courses/7/assignment_groups"


@pytest.fixture(autouse=True)
def canvas_settings(settings):
    """Use a fixed, non-secret Canvas origin."""
    settings.CANVAS_BASE_URL = "https://canvas.example.edu/"


def response(payload, *, status=200, next_url=None, headers=None):
    """A requests-like response with pagination links."""
    result = Mock(status_code=status)
    result.headers = headers or {}
    result.json.return_value = payload
    result.links = {"next": {"url": next_url}} if next_url else {}
    return result


def submission(**changes):
    """My graded submission for an assignment, with any fields changed."""
    return {"score": 86, "excused": False, **changes}


def assignment(**changes):
    """A graded Canvas assignment, with any fields changed."""
    return {"id": 11, "name": "Midterm", "points_possible": 100, "omit_from_final_grade": False,
            "grading_type": "points", "submission": submission(), **changes}


def group(**changes):
    """A Canvas assignment group (a grade category), with any fields changed."""
    return {"id": 1, "name": "Exams", "group_weight": 60, "rules": {},
            "assignments": [assignment()], **changes}


@pytest.mark.unit
def test_assignment_groups_request_asks_for_assignments_and_my_submissions():
    """The request asks Canvas for each category with its assignments and my scores."""
    groups = [group(), group(id=2, name="Homework", group_weight=40, rules={"drop_lowest": 1},
                             assignments=[assignment(id=12, submission=None)])]
    with patch("accounts.canvas_client.requests.get", return_value=response(groups)) as get:
        assert list_assignment_groups("fake-token", 7) == groups
    get.assert_called_once_with(
        GROUPS_URL,
        headers={"Authorization": "Bearer fake-token"},
        params={"include[]": ["assignments", "submission"], "per_page": 100},
        timeout=10,
        allow_redirects=False,
    )


@pytest.mark.unit
def test_assignment_groups_include_every_page():
    """Given two pages of categories, return both without resending the first page's query."""
    next_url = f"{GROUPS_URL}?page=2"
    with patch("accounts.canvas_client.requests.get", side_effect=[
        response([group()], next_url=next_url),
        response([group(id=2, name="Homework")]),
    ]) as get:
        assert list_assignment_groups("fake-token", 7) == [group(), group(id=2, name="Homework")]
    assert get.call_count == 2
    assert get.call_args_list[1].args == (next_url,)
    assert get.call_args_list[1].kwargs["params"] is None


@pytest.mark.unit
def test_assignment_groups_refuse_a_next_page_on_another_origin():
    """A next-page link off our Canvas host is refused, so the token never goes there."""
    with patch("accounts.canvas_client.requests.get", return_value=response(
        [group()], next_url="https://attacker.example/api/v1/courses/7/assignment_groups",
    )):
        with pytest.raises(CanvasAPIError):
            list_assignment_groups("fake-token", 7)


@pytest.mark.unit
def test_assignment_groups_request_reuses_the_supplied_session():
    """The request goes through the caller's session, not a new connection."""
    session = Mock()
    session.get.return_value = response([group()])
    with patch("accounts.canvas_client.requests.get") as get:
        list_assignment_groups("fake-token", 7, session=session)
    get.assert_not_called()
    session.get.assert_called_once()


@pytest.mark.unit
def test_flags_canvas_sends_as_null_are_read_as_unset():
    """Canvas sends excused as null on ordinary submissions; that's not an error."""
    groups = [group(assignments=[assignment(omit_from_final_grade=None, grading_type=None,
                                            submission=submission(excused=None))])]
    with patch("accounts.canvas_client.requests.get", return_value=response(groups)):
        try:
            loaded = list_assignment_groups("fake-token", 7)
        except CanvasAPIError:
            pytest.fail("Null flags from Canvas were rejected as unreadable grade data")
    assert loaded == groups


@pytest.mark.unit
@pytest.mark.parametrize("groups", [
    ["Exams"],
    [group(id="1")],
    [group(id=True)],
    [group(name=5)],
    [group(group_weight="60")],
    [group(group_weight=True)],
    [group(group_weight=float("nan"))],
    [group(group_weight=float("inf"))],
    [group(group_weight=10**400)],
    [group(group_weight=-5)],
    [group(group_weight=1000.01)],
    [group(rules="drop 1")],
    [group(rules={"drop_lowest": "1"})],
    [group(rules={"drop_lowest": 1.5})],
    [group(assignments="none")],
    [group(assignments=[5])],
    [group(assignments=[assignment(id="11")])],
    [group(assignments=[assignment(name=None)])],
    [group(assignments=[assignment(points_possible="100")])],
    [group(assignments=[assignment(points_possible=True)])],
    [group(assignments=[assignment(points_possible=float("nan"))])],
    [group(assignments=[assignment(points_possible=-1)])],
    [group(assignments=[assignment(points_possible=10**400)])],
    [group(assignments=[assignment(omit_from_final_grade="false")])],
    [group(assignments=[assignment(grading_type=5)])],
    [group(assignments=[assignment(submission="graded")])],
    [group(assignments=[assignment(submission=submission(score="86"))])],
    [group(assignments=[assignment(submission=submission(score=True))])],
    [group(assignments=[assignment(submission=submission(score=float("nan")))])],
    [group(assignments=[assignment(submission=submission(score=-1))])],
    [group(assignments=[assignment(submission=submission(score=10**400))])],
    [group(assignments=[assignment(submission=submission(excused="true"))])],
], ids=["group-not-an-object", "group-id-not-a-number", "group-id-true-or-false",
        "group-name-not-text", "weight-not-a-number", "weight-true-or-false", "weight-nan",
        "weight-infinite", "weight-huge-integer", "weight-negative", "weight-over-1000",
        "rules-not-an-object", "drop-count-not-a-number", "drop-count-not-whole",
        "assignments-not-a-list", "assignment-not-an-object", "assignment-id-not-a-number",
        "assignment-name-not-text", "points-not-a-number", "points-true-or-false", "points-nan",
        "points-negative", "points-huge-integer", "not-counted-flag-not-true-or-false",
        "grading-type-not-text", "submission-not-an-object", "score-not-a-number",
        "score-true-or-false", "score-nan", "score-negative", "score-huge-integer",
        "excused-flag-not-true-or-false"])
def test_malformed_assignment_groups_are_not_treated_as_success(groups):
    """Categories Canvas sends in an unreadable shape are a Canvas problem, never graded."""
    with patch("accounts.canvas_client.requests.get", return_value=response(groups)):
        with pytest.raises(CanvasAPIError):
            list_assignment_groups("fake-token", 7)
