"""App configuration for accounts."""
from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Configuration for the accounts app."""
    name = "accounts"

    def ready(self):
        # pylint: disable-next=import-outside-toplevel  # admin imports models, so wait for ready()
        from django.contrib import admin

        # pylint: disable-next=import-outside-toplevel  # the form imports auth models, same reason
        from .login_forms import AdminLoginAuthenticationForm

        admin.site.login_form = AdminLoginAuthenticationForm
