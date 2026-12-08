"""Forms for account creation and Canvas connection credentials."""
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import ValidationError


class RegistrationForm(UserCreationForm):  # pylint: disable=too-many-ancestors
    """Validate a new username and password without disclosing taken usernames."""

    class Meta:  # pylint: disable=too-few-public-methods
        """Use Django's built-in user model with only a username field."""
        model = get_user_model()
        fields = ("username",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.username_taken = False

    def clean_username(self):
        """Record case-insensitive duplicates without surfacing an existence error."""
        username = self.cleaned_data.get("username")
        self.username_taken = bool(
            username
            and self._meta.model.objects.filter(username__iexact=username).exists()
        )
        return username

    def validate_unique(self):
        """Skip model-level username uniqueness so duplicates never appear in form errors."""
        exclude = self._get_validation_exclusions()
        exclude.add("username")
        try:
            self.instance.validate_unique(exclude=exclude)
        except ValidationError as exc:
            self._update_errors(exc)


class CanvasConnectionForm(forms.Form):
    """Collect the canvas API token without displaying it"""

    token = forms.CharField(
        widget=forms.PasswordInput(
            render_value=False,
            attrs={"placeholder": "Paste your Canvas API Token"}
        ),
        strip=True,
        required=True,
        label="Canvas personal access token",
    )
