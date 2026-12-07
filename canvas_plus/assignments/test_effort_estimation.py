"""Tests for automatic effort-estimation quota enforcement."""

from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.models import QuerySet
from django.utils import timezone

from assignments.effort_estimation import (
    AI_CALL_LIMIT,
    EffortEstimationQuotaUnavailable,
    reserve_ai_call,
)
from assignments.models import EffortEstimateAICall


@pytest.mark.django_db
def test_quota_reservation_allows_twenty_calls_then_rejects():
    """The rolling quota reserves exactly 20 calls for one user."""
    user = get_user_model().objects.create_user(username="reservation-owner")

    for _ in range(AI_CALL_LIMIT):
        assert reserve_ai_call(user) is True

    assert reserve_ai_call(user) is False
    assert EffortEstimateAICall.objects.filter(user=user).count() == AI_CALL_LIMIT


@pytest.mark.integration
@pytest.mark.django_db(transaction=True)
def test_postgres_lock_concurrent_reservations_cannot_exceed_quota():
    """Simultaneous requests cannot both reserve the last available call."""
    user = get_user_model().objects.create_user(username="reservation-concurrent")
    EffortEstimateAICall.objects.bulk_create([
        EffortEstimateAICall(user=user) for _ in range(AI_CALL_LIMIT - 1)
    ])
    start = Barrier(2, timeout=5)
    counted = Barrier(2, timeout=2)
    original_count = QuerySet.count

    def count_then_wait(queryset):
        result = original_count(queryset)
        if queryset.model is EffortEstimateAICall:
            try:
                counted.wait()
            except BrokenBarrierError:
                pass
        return result

    def reserve():
        try:
            start.wait()
            try:
                return reserve_ai_call(user)
            except EffortEstimationQuotaUnavailable:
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
