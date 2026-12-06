"""App configuration for accounts."""
from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Configuration for the accounts app."""
    name = "accounts"

    def ready(self):
        # Import admin only after app loading; it imports admin model modules.
        from django.contrib import admin  # pylint: disable=import-outside-toplevel

        # The login form is needed only when registering it with the admin site.
        from .login_forms import AdminLoginAuthenticationForm  # pylint: disable=import-outside-toplevel

        admin.site.login_form = AdminLoginAuthenticationForm
