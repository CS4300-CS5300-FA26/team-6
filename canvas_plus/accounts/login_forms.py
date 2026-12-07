"""Authentication forms that report missing-field failures to Django Axes."""
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.signals import user_login_failed
from django.core.exceptions import ValidationError

LOGIN_FAILURE_MESSAGE = (
    "Unable to sign in. Check your username and password, or try again later."
)


class AxesFailureSignalMixin:
    """Report failures that Django's authentication form rejects before auth."""

    def __init__(self, *args, **kwargs):
        """Allow missing credentials through field validation to generic handling."""
        super().__init__(*args, **kwargs)
        self.fields["username"].required = False
        self.fields["password"].required = False

    def clean(self):
        """Authenticate present credentials and signal failures for blank input."""
        cleaned_data = super().clean()
        username = cleaned_data.get("username") or ""
        password = cleaned_data.get("password")
        if not username or not password:
            user_login_failed.send(
                sender=type(self),
                request=self.request,
                credentials={"username": username},
            )
            raise self.get_invalid_login_error()
        return cleaned_data

    def get_invalid_login_error(self):
        """Return the same non-disclosing error used for every failed login."""
        return ValidationError(LOGIN_FAILURE_MESSAGE, code="invalid_login")


class StudentAuthenticationForm(AxesFailureSignalMixin, AuthenticationForm):
    """Authentication form used by the student sign-in view."""


class AdminLoginAuthenticationForm(AxesFailureSignalMixin, AdminAuthenticationForm):
    """Authentication form used by Django admin sign-in."""
