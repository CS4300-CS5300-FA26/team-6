"""Tests for automatic effort-estimation quota enforcement."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from assignments.effort_estimation import AI_CALL_LIMIT, reserve_ai_call
from assignments.models import EffortEstimateAICall


@pytest.mark.django_db
def test_quota_reservation_allows_twenty_calls_then_rejects():
    """The rolling quota reserves exactly 20 calls for one user."""
    user = get_user_model().objects.create_user(username="reservation-owner")

    for _ in range(AI_CALL_LIMIT):
        assert reserve_ai_call(user) is True

    assert reserve_ai_call(user) is False
    assert EffortEstimateAICall.objects.filter(user=user).count() == AI_CALL_LIMIT


@pytest.mark.django_db
def test_quota_reservation_expires_old_usage():
    """Calls older than 60 minutes no longer consume the quota."""
    user = get_user_model().objects.create_user(username="reservation-expiry")
    EffortEstimateAICall.objects.bulk_create([
        EffortEstimateAICall(
            user=user,
            created_at=timezone.now() - timedelta(minutes=61),
        )
        for _ in range(AI_CALL_LIMIT)
    ])

    assert reserve_ai_call(user) is True
    assert EffortEstimateAICall.objects.filter(user=user).count() == 1


@pytest.mark.django_db
def test_quota_reservation_is_independent_per_user():
    """One user's active calls do not consume another user's quota."""
    first = get_user_model().objects.create_user(username="reservation-first")
    second = get_user_model().objects.create_user(username="reservation-second")

    for _ in range(AI_CALL_LIMIT):
        assert reserve_ai_call(first) is True

    assert reserve_ai_call(first) is False
    assert reserve_ai_call(second) is True
