"""Authentication forms that report missing-field failures to Django Axes."""
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.signals import user_login_failed


class AxesFailureSignalMixin:
    """Report failures that Django's authentication form rejects before auth."""

    def clean(self):
        cleaned_data = super().clean()
        username = cleaned_data.get("username") or ""
        password = cleaned_data.get("password")
        if not username or not password:
            user_login_failed.send(
                sender=type(self),
                request=self.request,
                credentials={"username": username},
            )
        return cleaned_data


class StudentAuthenticationForm(AxesFailureSignalMixin, AuthenticationForm):
    """Authentication form used by the student sign-in view."""


class AdminLoginAuthenticationForm(AxesFailureSignalMixin, AdminAuthenticationForm):
    """Authentication form used by Django admin sign-in."""