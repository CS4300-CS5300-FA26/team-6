"""Tests for per-user AI and Canvas call budgets (pentest finding I6)."""

from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection
from django.db.models import QuerySet
from django.utils import timezone

from assignments.models import ProviderCall
from assignments.usage_budget import (
    AI,
    BUDGETS,
    CANVAS,
    UsageBudgetUnavailable,
    budget_message,
    reserve_call,
    reserve_or_explain,
)

AI_LIMIT, AI_WINDOW = BUDGETS[AI]
CANVAS_LIMIT, CANVAS_WINDOW = BUDGETS[CANVAS]


def make_user(username):
    """Create a plain student account."""
    return get_user_model().objects.create_user(username=username)


def use_up(user, kind, count=None, created_at=None):
    """Record a user's calls directly, as if they had already been made."""
    limit = BUDGETS[kind][0]
    ProviderCall.objects.bulk_create([
        ProviderCall(user=user, kind=kind, created_at=created_at or timezone.now())
        for _ in range(limit if count is None else count)
    ])


def test_ai_budget_is_a_daily_cap():
    """The report asks for a per-user daily cap on AI calls."""
    assert AI_WINDOW == timedelta(hours=24)


@pytest.mark.django_db
@pytest.mark.parametrize("kind", [AI, CANVAS])
def test_reservation_allows_the_limit_then_rejects(kind):
    """Each budget reserves exactly its configured number of calls."""
    user = make_user(f"reservation-owner-{kind}")
    limit = BUDGETS[kind][0]

    for _ in range(limit):
        assert reserve_call(user, kind) is True

    assert reserve_call(user, kind) is False
    assert ProviderCall.objects.filter(user=user, kind=kind).count() == limit


@pytest.mark.integration
@pytest.mark.django_db(transaction=True)
def test_postgres_lock_concurrent_reservations_cannot_exceed_budget():
    """Simultaneous requests cannot both reserve the last available call."""
    user = make_user("reservation-concurrent")
    use_up(user, AI, count=AI_LIMIT - 1)
    start = Barrier(2, timeout=5)
    counted = Barrier(2, timeout=2)
    original_count = QuerySet.count

    def count_then_wait(queryset):
        result = original_count(queryset)
        if queryset.model is ProviderCall:
            try:
                counted.wait()
            except BrokenBarrierError:
                pass
        return result

    def reserve():
        try:
            start.wait()
            try:
                return reserve_call(user, AI)
            except UsageBudgetUnavailable:
                return "unavailable"
        finally:
            connection.close()

    with patch.object(QuerySet, "count", count_then_wait):
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(lambda _: reserve(), range(2)))

    assert outcomes.count(True) == 1
    if connection.vendor == "postgresql":
        assert outcomes.count(False) == 1
    else:
        assert outcomes.count(False) + outcomes.count("unavailable") == 1
    assert ProviderCall.objects.filter(user=user).count() == AI_LIMIT


@pytest.mark.django_db
@pytest.mark.parametrize("kind", [AI, CANVAS])
def test_budget_resets_once_calls_leave_the_window(kind):
    """Calls older than the budget's window no longer count."""
    user = make_user(f"reservation-expiry-{kind}")
    window = BUDGETS[kind][1]
    use_up(user, kind, created_at=timezone.now() - window - timedelta(minutes=1))

    assert reserve_call(user, kind) is True
    assert ProviderCall.objects.filter(user=user, kind=kind).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("kind", [AI, CANVAS])
def test_budget_is_independent_per_user(kind):
    """One user's exhaustion does not consume another user's allowance."""
    first = make_user(f"reservation-first-{kind}")
    second = make_user(f"reservation-second-{kind}")
    use_up(first, kind)

    assert reserve_call(first, kind) is False
    assert reserve_call(second, kind) is True


@pytest.mark.django_db
def test_ai_and_canvas_budgets_are_separate():
    """Running out of AI calls does not block Canvas pages, and the reverse."""
    ai_user = make_user("ai-spent")
    canvas_user = make_user("canvas-spent")
    use_up(ai_user, AI)
    use_up(canvas_user, CANVAS)

    assert reserve_call(ai_user, CANVAS) is True
    assert reserve_call(canvas_user, AI) is True


@pytest.mark.django_db
def test_database_failure_fails_closed():
    """When usage cannot be recorded, the call is refused, never allowed."""
    user = make_user("reservation-db-down")

    with patch.object(ProviderCall.objects, "filter", side_effect=DatabaseError):
        with pytest.raises(UsageBudgetUnavailable):
            reserve_call(user, AI)
        assert "could not be verified" in reserve_or_explain(user, AI)


@pytest.mark.django_db
def test_exhausted_budget_explains_limit_and_reset_time():
    """The refusal names the limit and when the oldest call frees up."""
    user = make_user("reservation-message")
    oldest = timezone.now() - timedelta(hours=3)
    use_up(user, AI, count=1, created_at=oldest)
    use_up(user, AI, count=AI_LIMIT - 1)
    reset_at = timezone.localtime(oldest + AI_WINDOW).strftime("%b %d, %I:%M %p")

    message = reserve_or_explain(user, AI)

    assert message == budget_message(user, AI)
    assert f"{AI_LIMIT} AI requests per 24 hours" in message
    assert reset_at in message
    assert ProviderCall.objects.filter(user=user).count() == AI_LIMIT


@pytest.mark.django_db
def test_reserve_or_explain_returns_none_when_reserved():
    """A call within budget is recorded and needs no explanation."""
    user = make_user("reservation-allowed")

    assert reserve_or_explain(user, CANVAS) is None
    assert ProviderCall.objects.filter(user=user, kind=CANVAS).count() == 1
