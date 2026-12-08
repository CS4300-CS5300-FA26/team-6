"""Transport-security and secure-cookie tests for production and local development."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

REPO_ROOT = Path(__file__).resolve().parents[2]
DJANGO_ROOT = REPO_ROOT / "canvas_plus"
MANAGE_PY = DJANGO_ROOT / "manage.py"

BASE_PRODUCTION_ENV = {
    "DJANGO_DEBUG": "False",
    "DJANGO_SECRET_KEY": "prod-test-secret-key-with-plenty-of-entropy-0123456789!@#$%",
    "BUCKETEER_AWS_ACCESS_KEY_ID": "fake-access",
    "BUCKETEER_AWS_SECRET_ACCESS_KEY": "fake-secret",
    "BUCKETEER_AWS_REGION": "fake-region",
    "BUCKETEER_BUCKET_NAME": "fake-bucket",
}

TRANSPORT_SETTINGS_KEYS = (
    "DEBUG",
    "SECURE_PROXY_SSL_HEADER",
    "SECURE_SSL_REDIRECT",
    "SESSION_COOKIE_SECURE",
    "CSRF_COOKIE_SECURE",
    "SECURE_HSTS_SECONDS",
    "SECURE_HSTS_INCLUDE_SUBDOMAINS",
    "SECURE_HSTS_PRELOAD",
)


def _subprocess_env(overrides):
    """Build an isolated environment for evaluating canvas_plus.settings."""
    env = os.environ.copy()
    for key in (
        "DJANGO_DEBUG",
        "DJANGO_SECRET_KEY",
        "DJANGO_SECURE_HSTS_SECONDS",
        "BUCKETEER_AWS_ACCESS_KEY_ID",
        "BUCKETEER_AWS_SECRET_ACCESS_KEY",
        "BUCKETEER_AWS_REGION",
        "BUCKETEER_BUCKET_NAME",
    ):
        env.pop(key, None)
    env.update(overrides)
    env["DJANGO_SETTINGS_MODULE"] = "canvas_plus.settings"
    env["PYTHONPATH"] = str(DJANGO_ROOT)
    return env


def _load_transport_settings(overrides):
    """Import canvas_plus.settings in a fresh Python process and return security settings."""
    script = (
        "import json; from django.conf import settings; "
        f"keys = {TRANSPORT_SETTINGS_KEYS!r}; "
        "data = {k: getattr(settings, k) for k in keys}; "
        "print(json.dumps(data))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=_subprocess_env(overrides),
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(result.stdout)
    if data["SECURE_PROXY_SSL_HEADER"] is not None:
        data["SECURE_PROXY_SSL_HEADER"] = tuple(data["SECURE_PROXY_SSL_HEADER"])
    return data


@pytest.mark.unit
def test_production_settings_enable_https_and_secure_cookies():
    """Given DEBUG disabled, settings enforce HTTPS, secure cookies, and conservative HSTS."""
    prod = _load_transport_settings(BASE_PRODUCTION_ENV)

    assert prod["DEBUG"] is False
    assert prod["SECURE_PROXY_SSL_HEADER"] == ("HTTP_X_FORWARDED_PROTO", "https")
    assert prod["SECURE_SSL_REDIRECT"] is True
    assert prod["SESSION_COOKIE_SECURE"] is True
    assert prod["CSRF_COOKIE_SECURE"] is True
    assert prod["SECURE_HSTS_SECONDS"] == 3600
    assert prod["SECURE_HSTS_INCLUDE_SUBDOMAINS"] is True
    assert prod["SECURE_HSTS_PRELOAD"] is False


@pytest.mark.unit
def test_production_hsts_seconds_is_configurable_via_env():
    """Given DJANGO_SECURE_HSTS_SECONDS in production, settings apply the configured max-age."""
    prod = _load_transport_settings(
        {**BASE_PRODUCTION_ENV, "DJANGO_SECURE_HSTS_SECONDS": "600"}
    )

    assert prod["SECURE_HSTS_SECONDS"] == 600


@pytest.mark.unit
def test_debug_settings_disable_https_enforcement_for_local_http():
    """Given DEBUG enabled, local HTTP development disables redirects, secure cookies, and HSTS."""
    dev = _load_transport_settings(
        {
            "DJANGO_DEBUG": "True",
            "DJANGO_SECURE_HSTS_SECONDS": "3600",
        }
    )

    assert dev["DEBUG"] is True
    assert dev["SECURE_SSL_REDIRECT"] is False
    assert dev["SESSION_COOKIE_SECURE"] is False
    assert dev["CSRF_COOKIE_SECURE"] is False
    assert dev["SECURE_HSTS_SECONDS"] == 0
    assert dev["SECURE_HSTS_INCLUDE_SUBDOMAINS"] is False


@pytest.mark.integration
def test_deploy_check_reports_no_missing_transport_security_settings():
    """Django's --deploy security checks pass with no missing transport-security warnings."""
    result = subprocess.run(
        [
            sys.executable,
            str(MANAGE_PY),
            "check",
            "--deploy",
            "--tag",
            "security",
            "--fail-level",
            "WARNING",
        ],
        env=_subprocess_env(BASE_PRODUCTION_ENV),
        capture_output=True,
        text=True,
        check=False,
    )
    combined = f"{result.stdout}\n{result.stderr}"

    assert result.returncode == 0, combined
    for code in (
        "security.W004",
        "security.W005",
        "security.W008",
        "security.W012",
        "security.W016",
    ):
        assert code not in combined


@pytest.mark.integration
class ProductionHttpsBehaviorTests(TestCase):
    """Exercise HTTP redirect, proxy loop prevention, secure cookies, and HSTS responses."""

    PROXIED_HTTPS_HEADERS = {
        "HTTP_HOST": "testserver",
        "HTTP_X_FORWARDED_PROTO": "https",
    }

    @classmethod
    def setUpClass(cls):
        cls.prod_settings = _load_transport_settings(BASE_PRODUCTION_ENV)
        cls.dev_settings = _load_transport_settings({"DJANGO_DEBUG": "True"})
        super().setUpClass()

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="https_student",
            password="Correct-Pass-123",
        )

    def test_http_request_redirects_to_https_without_hsts_header(self):
        """Plain HTTP requests redirect to HTTPS and do not emit HSTS over HTTP."""
        with override_settings(**self.prod_settings):
            response = self.client.get("/")

        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "https://testserver/")
        self.assertNotIn("Strict-Transport-Security", response)

    def test_proxied_https_request_avoids_redirect_loop_and_sets_hsts(self):
        """Requests forwarded as HTTPS by the proxy return 200 with conservative HSTS."""
        with override_settings(**self.prod_settings):
            landing = self.client.get("/", HTTP_X_FORWARDED_PROTO="https")
            health = self.client.get("/health/", HTTP_X_FORWARDED_PROTO="https")

        self.assertEqual(landing.status_code, 200)
        self.assertEqual(health.status_code, 200)
        self.assertEqual(
            landing["Strict-Transport-Security"],
            "max-age=3600; includeSubDomains",
        )
        self.assertNotIn("preload", landing["Strict-Transport-Security"])

    def test_production_https_sets_secure_session_and_csrf_cookies(self):
        """Given production HTTPS with CSRF enforced, a valid login issues Secure cookies."""
        csrf_client = Client(enforce_csrf_checks=True)
        with override_settings(**self.prod_settings):
            login_page = csrf_client.get(reverse("login"), **self.PROXIED_HTTPS_HEADERS)
            self.assertTrue(login_page.cookies["csrftoken"]["secure"])
            token = csrf_client.cookies["csrftoken"].value
            login_response = csrf_client.post(
                reverse("login"),
                {
                    "username": "https_student",
                    "password": "Correct-Pass-123",
                    "csrfmiddlewaretoken": token,
                },
                HTTP_ORIGIN="https://testserver",
                **self.PROXIED_HTTPS_HEADERS,
            )

        self.assertEqual(login_response.status_code, 302)
        self.assertTrue(login_response.cookies["sessionid"]["secure"])

    def test_production_https_login_rejects_missing_csrf_token_or_untrusted_origin(self):
        """Given production HTTPS with CSRF enforced, missing tokens or foreign origins get 403."""
        csrf_client = Client(enforce_csrf_checks=True)
        with override_settings(**self.prod_settings):
            missing_token_response = csrf_client.post(
                reverse("login"),
                {"username": "https_student", "password": "Correct-Pass-123"},
                HTTP_ORIGIN="https://testserver",
                **self.PROXIED_HTTPS_HEADERS,
            )
            csrf_client.get(reverse("login"), **self.PROXIED_HTTPS_HEADERS)
            token = csrf_client.cookies["csrftoken"].value
            bad_origin_response = csrf_client.post(
                reverse("login"),
                {
                    "username": "https_student",
                    "password": "Correct-Pass-123",
                    "csrfmiddlewaretoken": token,
                },
                HTTP_ORIGIN="https://evil.example",
                **self.PROXIED_HTTPS_HEADERS,
            )

        self.assertEqual(missing_token_response.status_code, 403)
        self.assertNotIn("sessionid", missing_token_response.cookies)
        self.assertEqual(bad_origin_response.status_code, 403)
        self.assertNotIn("sessionid", bad_origin_response.cookies)
        self.assertNotIn("sessionid", csrf_client.cookies)

    def test_debug_mode_keeps_plain_http_functional_without_redirect_or_hsts(self):
        """Failure/dev path: with DEBUG enabled, HTTP requests are not redirected to HTTPS."""
        with override_settings(**self.dev_settings):
            response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Strict-Transport-Security", response)
        self.assertFalse(response.cookies["csrftoken"]["secure"])
