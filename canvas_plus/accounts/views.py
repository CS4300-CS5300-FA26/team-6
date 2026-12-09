"""Views for account creation, sign in, and sign out."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.hashers import make_password
from django.db import IntegrityError, transaction
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from axes.models import AccessLog

from assignments.usage_budget import CANVAS, reserve_or_explain
from calendar_feed.models import CalendarSubscription
from calendar_feed.services import issue_subscription

from .forms import (
    AccountPasswordChangeForm, CanvasConnectionForm, DeleteAccountForm, RegistrationForm,
)
from .canvas_client import CanvasAPIError, CanvasAuthenticationError, canvas_base_url, list_courses
from .models import CanvasConnection
from .login_forms import StudentAuthenticationForm
from .registration_throttle import (
    CHALLENGE_ERROR_MESSAGE,
    REGISTRATION_THROTTLE_MESSAGE,
    is_registration_throttled,
    issue_registration_challenge,
    registration_attempt_count,
    verify_registration_challenge,
)

REGISTRATION_FEEDBACK_MESSAGE = (
    "If that username was available, your account is ready — sign in below. "
    "If you can't sign in, register again with a different username."
)


def register_view(request):
    """Show the registration form, or handle a valid POST without disclosing taken usernames."""
    if request.method == "POST":
        attempts_before = registration_attempt_count(request)
        if is_registration_throttled(request):
            return render(
                request,
                "accounts/register.html",
                {
                    "form": RegistrationForm(),
                    "throttle_error": REGISTRATION_THROTTLE_MESSAGE,
                },
                status=429,
            )
        if (
            attempts_before >= settings.REGISTRATION_CHALLENGE_AFTER
            and not verify_registration_challenge(request)
        ):
            form = RegistrationForm(
                initial={"username": request.POST.get("username", "")},
            )
            form.fail_challenge(
                issue_registration_challenge(request),
                CHALLENGE_ERROR_MESSAGE,
            )
            return render(request, "accounts/register.html", {"form": form})

        form = RegistrationForm(request.POST)
        if form.is_valid():
            if form.username_taken:
                make_password(form.cleaned_data["password1"])
            else:
                try:
                    with transaction.atomic():
                        form.save()
                except IntegrityError:
                    pass
            messages.info(request, REGISTRATION_FEEDBACK_MESSAGE)
            return redirect("login")

        if registration_attempt_count(request) >= settings.REGISTRATION_CHALLENGE_AFTER:
            data = form.data.copy()
            data.pop("challenge_answer", None)
            form.data = data
            form.add_challenge_field(issue_registration_challenge(request))
        return render(request, "accounts/register.html", {"form": form})

    challenge_prompt = None
    if registration_attempt_count(request) >= settings.REGISTRATION_CHALLENGE_AFTER:
        challenge_prompt = issue_registration_challenge(request)
    form = RegistrationForm(challenge_prompt=challenge_prompt)
    return render(request, "accounts/register.html", {"form": form})


def login_view(request):
    """Show the sign-in form, or start a session on valid credentials."""
    form = StudentAuthenticationForm(request, data=request.POST or None)
    next_url = request.POST.get("next") or request.GET.get("next")

    if request.method == "POST" and form.is_valid():
        login(request, form.get_user())
        next_url = request.POST.get("next") or request.GET.get("next")
        if next_url and url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
            ):
            return redirect(next_url)
        return redirect("home")

    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": next_url},
    )

@sensitive_post_parameters("token")
@sensitive_variables("token", "feed_url")
@never_cache
@login_required
def settings_view(request):
    """Manage account settings, including the user's Canvas connection."""
    calendar_action = (
        request.method == "POST" and request.POST.get("action") == "calendar"
    )
    feed_url = None
    if calendar_action:
        token = issue_subscription(request.user)
        feed_url = request.build_absolute_uri(
            reverse("calendar_feed", args=[token])
        )

    form = CanvasConnectionForm(
        request.POST if request.method == "POST" and not calendar_action else None
    )
    connection = CanvasConnection.objects.filter(user=request.user).first()
    courses = None

    if request.method == "POST" and not calendar_action and form.is_valid():

        token = form.cleaned_data["token"]

        try:
            refusal = reserve_or_explain(request.user, CANVAS)
            if refusal:
                raise CanvasAPIError(refusal)  # shown like any other Canvas failure
            courses = list_courses(token)
            candidate = connection or CanvasConnection(user=request.user)
            candidate.set_token(token)
            candidate.canvas_url = canvas_base_url()
            candidate.save()
            connection = candidate
        except CanvasAuthenticationError:
            courses = None
            form.add_error("token", "Invalid token. Check your token and try again.")
        except CanvasAPIError as error:
            courses = None
            form.add_error(None, str(error))
        except ImproperlyConfigured:
            courses = None
            form.add_error(
                None, "Canvas connection is not configured. Please contact the administrator."
            )

    return render(request, "accounts/settings.html", {
        "form": form,
        "courses": courses,
        "canvas_connected": courses is not None,
        "saved_token_last_four": connection.token_last_four if connection else "",
        "canvas_connection_expired": connection is not None and not connection.is_valid,
        "calendar_feed_url": feed_url,
        "has_calendar_subscription": CalendarSubscription.objects.filter(
            user=request.user
        ).exists(),
    })


def _lock_user_row(user):
    """Hold the user's row until commit so a password change and a deletion cannot overlap."""
    get_user_model().objects.select_for_update().filter(pk=user.pk).first()


@sensitive_post_parameters()
@never_cache
@login_required
def password_change_view(request):
    """Change the password, keep this session, and sign out every other session."""
    if request.method != "POST":
        form = AccountPasswordChangeForm(request)
        return render(request, "accounts/password_change.html", {"form": form})

    with transaction.atomic():
        _lock_user_row(request.user)
        form = AccountPasswordChangeForm(request, request.POST)
        if not form.is_valid():
            return render(request, "accounts/password_change.html", {"form": form})
        user = form.save(commit=False)
        # An update, never an insert: save() would recreate a row a deletion just removed.
        updated = get_user_model().objects.filter(pk=user.pk).update(password=user.password)

    if not updated:
        logout(request)
        messages.info(request, "Your account was deleted.")
        return redirect("login")
    # The new password hash invalidates other sessions; keep this one signed in.
    update_session_auth_hash(request, user)
    messages.success(request, "Your password was changed. Other devices were signed out.")
    return redirect("settings")


@never_cache
@login_required
def disconnect_canvas_view(request):
    """Confirm on GET; on POST delete the saved connection and its encrypted token."""
    connection = CanvasConnection.objects.filter(user=request.user)
    if request.method == "POST":
        deleted, _ = connection.delete()
        if deleted:
            messages.success(request, "Canvas disconnected. Your saved token was deleted.")
        else:
            messages.info(request, "No Canvas connection was saved.")
        return redirect("settings")
    return render(
        request, "accounts/disconnect_canvas.html", {"canvas_saved": connection.exists()}
    )


@sensitive_post_parameters()
@never_cache
@login_required
def delete_account_view(request):
    """Confirm with the current password, then delete the account and everything it owns."""
    if request.method != "POST":
        form = DeleteAccountForm(request)
        return render(request, "accounts/delete_account.html", {"form": form})

    with transaction.atomic():
        # Check the password under the row lock so a password change cannot slip in between.
        _lock_user_row(request.user)
        form = DeleteAccountForm(request, request.POST)
        if not form.is_valid():
            return render(request, "accounts/delete_account.html", {"form": form})
        user = request.user
        # Cascades remove every owned row; stored uploads are deleted after commit.
        AccessLog.objects.filter(username=user.get_username()).delete()
        user.delete()
    logout(request)
    messages.info(request, "Your account and stored files were deleted.")
    return redirect("login")


@require_POST
def logout_view(request):
    """End the session; POST only so the CSRF token protects it."""
    logout(request)
    return redirect("home")
