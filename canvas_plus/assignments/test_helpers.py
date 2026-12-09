"""Shared setup helpers for assignments integration tests."""

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import override_settings

from accounts.models import CanvasConnection


def configure_canvas_user(
    test_case,
    *,
    username="canvas-student",
    password="test-password-123",
    token="fake-canvas-token",
):
    """Set up a logged-in user with a test Canvas connection."""
    settings_override = override_settings(
        CANVAS_BASE_URL="https://canvas.example.edu",
        CANVAS_TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    )
    settings_override.enable()
    test_case.addCleanup(settings_override.disable)
    user = get_user_model().objects.create_user(
        username=username,
        password=password,
    )
    connection = CanvasConnection(
        user=user,
        canvas_url="https://canvas.example.edu",
    )
    connection.set_token(token)
    connection.save()
    test_case.client.force_login(user)
    return user, connection


def sample_canvas_assignment(due_date):
    """Return a normalized Canvas assignment dict for assignments page tests."""
    return {
        "id": 101,
        "course_id": 42,
        "title": "Canvas Project 1",
        "course_name": "CS 4300",
        "canvas_assignment_id": 101,
        "canvas_course_id": 42,
        "due_date": due_date,
        "submitted": False,
    }
