"""Tests for the Django Axes client-IP resolver."""
from importlib import import_module
from ipaddress import ip_address

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase, override_settings

RESOLVER_PATH = "accounts.login_client_ip.get_client_ip"


class LoginClientIPTests(SimpleTestCase):
    """The Axes hook trusts forwarded addresses only behind Heroku ingress."""

    def setUp(self):
        """Create a request factory and load the configured resolver."""
        self.factory = RequestFactory()
        self.resolver = self.load_resolver()

    def load_resolver(self):
        """Import the resolver through the configured module path."""
        module_name, function_name = RESOLVER_PATH.rsplit(".", 1)
        return getattr(import_module(module_name), function_name)

    def make_request(self, remote_addr="10.0.0.5", forwarded_for=None):
        """Build a local request with the supplied proxy metadata."""
        headers = {"REMOTE_ADDR": remote_addr}
        if forwarded_for is not None:
            headers["HTTP_X_FORWARDED_FOR"] = forwarded_for
        return self.factory.get("/", **headers)

    def test_axes_setting_points_to_client_ip_resolver(self):
        """Axes uses the single configured resolver hook."""
        configured_resolver = settings.AXES_CLIENT_IP_CALLABLE
        if isinstance(configured_resolver, str):
            configured_resolver = configured_resolver.removeprefix(".")
        self.assertEqual(configured_resolver, RESOLVER_PATH)

    @override_settings(HEROKU_TRUSTED_INGRESS=True)
    def test_trusted_ingress_uses_rightmost_valid_forwarded_ipv4_or_ipv6(self):
        """Choose the rightmost syntactically valid forwarded IP address."""
        cases = (
            ("192.0.2.10, invalid, 2001:db8::5", "2001:db8::5"),
            ("garbage, 198.51.100.8, 203.0.113.9", "203.0.113.9"),
            ("192.0.2.1, invalid", "192.0.2.1"),
        )
        for forwarded_for, expected in cases:
            with self.subTest(forwarded_for=forwarded_for):
                request = self.make_request(forwarded_for=forwarded_for)
                resolved = self.resolver(request)
                self.assertEqual(resolved, expected)
                self.assertEqual(ip_address(resolved).version, ip_address(expected).version)

    @override_settings(HEROKU_TRUSTED_INGRESS=True)
    def test_missing_empty_or_malformed_forwarded_header_uses_remote_addr(self):
        """Fallback to REMOTE_ADDR when no forwarded IP is valid."""
        for forwarded_for in (None, "", "invalid, 999.999.999.999, [::1"):
            with self.subTest(forwarded_for=forwarded_for):
                request = self.make_request(
                    remote_addr="192.0.2.44",
                    forwarded_for=forwarded_for,
                )
                self.assertEqual(self.resolver(request), "192.0.2.44")

    @override_settings(HEROKU_TRUSTED_INGRESS=False)
    def test_untrusted_request_ignores_forwarded_header(self):
        """Never trust X-Forwarded-For outside configured Heroku ingress."""
        request = self.make_request(
            remote_addr="198.51.100.20",
            forwarded_for="203.0.113.99, 192.0.2.99",
        )
        self.assertEqual(self.resolver(request), "198.51.100.20")
