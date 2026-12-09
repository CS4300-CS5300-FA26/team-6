"""Django Settings Used specifically for testing."""

# Test settings start from every production setting, then override a few below.
# pylint: disable-next=wildcard-import,unused-wildcard-import  # Django settings override pattern
from .settings import *
from . import settings as base_settings

#Copy normal installed apps and add behave-django.
INSTALLED_APPS = [
    *base_settings.INSTALLED_APPS,
    "behave_django",
]

# Tests render templates without running collectstatic, so they must not depend
# on WhiteNoise's generated staticfiles manifest.
# Upload tests must stay on disk even when production bucket settings are present.
STORAGES = {
    **base_settings.STORAGES,
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

# Cached Canvas data must not leak between tests; caching tests opt in to LOCMEM_CACHE.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# Permit synthetic client addresses in the isolated test environment
# so existing authentication tests continue testing login protection.
ADMIN_ALLOWED_IPS = ["0.0.0.0/0", "::/0"]
ADMIN_URL_PATH = "admin/"
HEROKU_TRUSTED_INGRESS = False

# Test client requests run over plain HTTP unless a test opts into production HTTPS settings.
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0

# Enforce the default CSP in tests even if a local .env enables DJANGO_CSP_REPORT_ONLY.
SECURE_CSP = base_settings.CONTENT_SECURITY_POLICY
SECURE_CSP_REPORT_ONLY = {}
