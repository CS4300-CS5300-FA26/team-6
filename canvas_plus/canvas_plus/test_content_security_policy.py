"""Content-Security-Policy tests (issue #178, pentest item I2)."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.test import override_settings
from django.urls import reverse

DJANGO_ROOT = Path(__file__).resolve().parents[1]

# Every tag that would only run (or style the page) if the policy allowed inline content.
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>", re.IGNORECASE)
EVENT_HANDLER = re.compile(r"<[^>]*\son[a-z]+\s*=", re.IGNORECASE)
INLINE_STYLE = re.compile(r"<style\b|\sstyle\s*=", re.IGNORECASE)
# htmx attributes that evaluate JS via Function()/eval() and break without 'unsafe-eval'.
HTMX_EVAL = re.compile(
    r"""<[^>]*\s(?:data-)?hx-(?:on[:\-]|vars\s*=|vals\s*=\s*["']\s*(?:js|javascript):)""",
    re.IGNORECASE,
)
HTMX_TRIGGER = re.compile(
    r"""\b(?:data-)?hx-trigger\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.IGNORECASE,
)
HTMX_EVENT_FILTER = re.compile(r"(?:^|,)\s*(?:every\s+[^\s,\[]+\s*|[^\s,\[]+)\[")


def _directives(header):
    """Split a CSP header into {directive: [sources]}."""
    parts = (part.split() for part in header.split(";") if part.strip())
    return {name: sources for name, *sources in parts}


def _project_templates():
    return [
        path for path in DJANGO_ROOT.rglob("templates/**/*.html")
        if "site-packages" not in path.parts
    ]


@pytest.mark.integration
@pytest.mark.django_db
def test_pages_send_a_policy_that_only_runs_our_own_scripts(client):
    """Given any page, the browser is told to run only scripts and styles served by Canvas+."""
    response = client.get(reverse("login"))

    policy = _directives(response.headers["Content-Security-Policy"])
    assert policy["default-src"] == ["'self'"]
    assert policy["object-src"] == ["'none'"]
    assert policy["base-uri"] == ["'none'"]
    assert policy["form-action"] == ["'self'"]
    # No script-src or style-src override: both fall back to default-src 'self'.
    assert "script-src" not in policy
    assert "style-src" not in policy
    header = response.headers["Content-Security-Policy"]
    assert "unsafe-inline" not in header
    assert "unsafe-eval" not in header
    assert "Content-Security-Policy-Report-Only" not in response.headers


@pytest.mark.integration
@pytest.mark.django_db
def test_report_only_mode_sends_only_the_report_only_header(client):
    """In report-only rollout mode, responses emit the report-only header instead of enforcing."""
    with override_settings(
        SECURE_CSP={},
        SECURE_CSP_REPORT_ONLY=settings.CONTENT_SECURITY_POLICY,
    ):
        response = client.get(reverse("login"))

    assert "Content-Security-Policy" not in response.headers
    policy = _directives(response.headers["Content-Security-Policy-Report-Only"])
    assert policy["default-src"] == ["'self'"]
    assert policy["object-src"] == ["'none'"]
    assert policy["base-uri"] == ["'none'"]
    assert policy["form-action"] == ["'self'"]


@pytest.mark.unit
@pytest.mark.parametrize("template", _project_templates(), ids=lambda path: path.name)
def test_templates_have_no_inline_script_handlers_or_styles(template):
    """Inline code or htmx eval would be blocked by the policy, so templates must avoid them."""
    source = template.read_text(encoding="utf-8")
    assert not INLINE_SCRIPT.search(source), "move inline <script> into a static .js file"
    assert not EVENT_HANDLER.search(source), "attach event handlers from a static .js file"
    assert not INLINE_STYLE.search(source), "move inline styles into a static .css file"
    assert not HTMX_EVAL.search(source), "avoid htmx attributes that require 'unsafe-eval'"
    for match in HTMX_TRIGGER.finditer(source):
        trigger = match.group(1) if match.group(1) is not None else match.group(2)
        assert not HTMX_EVENT_FILTER.search(trigger), (
            "hx-trigger [...] event filters require 'unsafe-eval'; "
            "use target:<selector> or static JS"
        )


def _csp_settings(extra_env):
    env = {
        key: value for key, value in os.environ.items()
        if key not in {"DJANGO_CSP_REPORT_ONLY", "DJANGO_SETTINGS_MODULE"}
    }
    env.update(
        DJANGO_DEBUG="False",
        DJANGO_SECRET_KEY="fake-secret-key",
        BUCKETEER_AWS_ACCESS_KEY_ID="fake-access",
        BUCKETEER_AWS_SECRET_ACCESS_KEY="fake-secret",
        BUCKETEER_AWS_REGION="fake-region",
        BUCKETEER_BUCKET_NAME="fake-bucket",
        DJANGO_SETTINGS_MODULE="canvas_plus.settings",
        PYTHONPATH=str(DJANGO_ROOT),
        **extra_env,
    )
    script = (
        "import json; from django.conf import settings; "
        "print(json.dumps([settings.SECURE_CSP, settings.SECURE_CSP_REPORT_ONLY]))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], env=env, capture_output=True, text=True, check=True
    )
    return json.loads(result.stdout)


@pytest.mark.unit
def test_policy_is_enforced_by_default():
    """Without the rollout flag the browser blocks violations, not just reports them."""
    enforced, report_only = _csp_settings({})
    assert enforced["default-src"] == ["'self'"]
    assert not report_only


@pytest.mark.unit
def test_report_only_rollout_flag_moves_the_policy_to_the_report_only_header():
    """DJANGO_CSP_REPORT_ONLY=True sends the same policy without enforcing it."""
    enforced, report_only = _csp_settings({"DJANGO_CSP_REPORT_ONLY": "True"})
    assert not enforced
    assert report_only["default-src"] == ["'self'"]
