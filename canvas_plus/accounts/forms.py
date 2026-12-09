"""Forms for account creation and Canvas connection credentials."""
from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import PasswordChangeForm, UserCreationForm
from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables


# pylint: disable-next=too-many-ancestors  # the depth comes from Django's UserCreationForm
class RegistrationForm(UserCreationForm):
    """Validate a new username and password without disclosing taken usernames."""

    class Meta:  # pylint: disable=too-few-public-methods  # Django Meta is config, not behavior
        """Use Django's built-in user model with only a username field."""
        model = get_user_model()
        fields = ("username",)

    def __init__(self, *args, challenge_prompt=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.username_taken = False
        if challenge_prompt:
            self.add_challenge_field(challenge_prompt)

    def add_challenge_field(self, prompt):
        """Attach the server-issued arithmetic challenge field to this form."""
        self.fields["challenge_answer"] = forms.CharField(
            label=prompt,
            required=True,
            widget=forms.TextInput(attrs={"autocomplete": "off"}),
        )

    def fail_challenge(self, prompt, message):
        """Attach a fresh challenge and record an error on the challenge field only."""
        self.add_challenge_field(prompt)
        errors = self.errors
        errors["challenge_answer"] = self.error_class(
            [message],
            renderer=self.renderer,
            field_id=self["challenge_answer"].auto_id,
        )

    def clean_username(self):
        """Record case-insensitive duplicates without surfacing an existence error."""
        username = self.cleaned_data.get("username")
        self.username_taken = bool(
            username
            and get_user_model().objects.filter(username__iexact=username).exists()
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


CURRENT_PASSWORD_ERROR = (
    "Your current password was incorrect, or there were too many attempts. Try again later."
)


@sensitive_variables("password")
def confirm_current_password(request, password):
    """Check the signed-in student's password through the login rate limiter."""
    user = authenticate(request, username=request.user.get_username(), password=password)
    if user is None or user.pk != request.user.pk:
        raise ValidationError(CURRENT_PASSWORD_ERROR, code="password_incorrect")
    return password


class AccountPasswordChangeForm(PasswordChangeForm):
    """Django's password change form, with guesses counted like failed sign-ins."""

    def __init__(self, request, *args, **kwargs):
        self.request = request
        super().__init__(request.user, *args, **kwargs)

    def clean_old_password(self):
        """Verify the current password with authenticate() so Axes limits apply."""
        return confirm_current_password(self.request, self.cleaned_data["old_password"])


class DeleteAccountForm(forms.Form):
    """Require the current password and an explicit acknowledgement before deletion."""

    password = forms.CharField(
        label="Current password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    confirm = forms.BooleanField(
        label=(
            "I understand this permanently deletes my account, Canvas connection, "
            "assignments, study plans, and uploaded files."
        ),
    )

    def __init__(self, request, *args, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)

    def clean_password(self):
        """Verify the current password with authenticate() so Axes limits apply."""
        return confirm_current_password(self.request, self.cleaned_data["password"])
