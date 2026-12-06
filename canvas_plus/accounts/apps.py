"""App configuration for accounts."""
from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Configuration for the accounts app."""
    name = "accounts"

    def ready(self):
        from django.contrib import admin

        from .login_forms import AdminLoginAuthenticationForm

        admin.site.login_form = AdminLoginAuthenticationForm
