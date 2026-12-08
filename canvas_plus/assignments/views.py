"""Django views"""
import logging
from functools import partial

import requests
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django.db.models import Q
from ai_inference.exceptions import AIInferenceError
from accounts.canvas_client import (
    CanvasAPIError,
    CanvasAuthenticationError,
    canvas_base_url,
    canvas_origin,
    list_courses,
    list_all_assignments,
    list_graded_submissions,
    list_upcoming_assignments,
)
from courses.sync import index_canvas_course_content_if_needed
from courses.models import CourseContent
from accounts.models import CanvasConnection, SavedTokenError
from accounts.course_cache import cached_courses
from .grades import RECENT_WINDOW, recent_grades
from .models import Attachment, Assignment
from .priority import priority
from .sync import sync_canvas_assignments_if_needed
from .uploads import (
    remove_attachment as remove_attachment_record,
    save_attachments,
    validate_batch,
)
from .week import this_week_context
from .forms import AssignmentSearchForm, EffortEstimateForm
from .usage_budget import (
    AI,
    CANVAS,
    UsageBudgetUnavailable,
    budget_message,
    budget_status,
    reserve_call,
    reserve_or_explain,
)
from study_plan.effort_estimation import (
    estimate_and_save_assignment_effort,
    is_eligible_for_automatic_estimate,
)
from study_plan.exceptions import StudyPlanError
from study_plan.generate import generate_plan

MAX_ASSIGNMENT_PRIMARY_KEY = (1 << 63) - 1
logger = logging.getLogger(__name__)


@sensitive_variables("token")
def recently_graded_context(token, courses, session):
    """Context for the Recently graded section."""
    try:
        submissions = list_graded_submissions(
            token, courses, timezone.now() - RECENT_WINDOW, session=session
        )
    except CanvasAuthenticationError:
        raise
    except CanvasAPIError:
        return {"recently_graded_error": "Unable to load recently graded work right now."}
    else:
        return {"show_recently_graded": True, "recently_graded": recent_grades(submissions)}

@sensitive_variables("token")
def _index_course_content(user, token, courses, connection, session):
    """Index course content without disrupting assignment loading."""

    try:
        # Retrieve indexing results, including cached course failures.
        _, failed_courses = index_canvas_course_content_if_needed(
            user=user,
            token=token,
            courses=courses,
            connection=connection,
            session=session,
        )

    except CanvasAuthenticationError:
        # Allow the caller to handle expired Canvas credentials.
        raise

    except Exception:  # pylint: disable=broad-exception-caught
        # Preserve assignment loading if unexpected indexing errors occur.
        return {
            "course_content_index_error": (
                "Unable to index Canvas course content. Please try again."
            )
        }

    # Warn the student if any active courses could not be indexed.
    # This applies to both fresh indexing runs and cached results.
    if failed_courses:
        return {
            "course_content_index_error": (
                "Some Canvas course content could not be indexed. "
                "Search results may be incomplete."
            )
        }

    # Fully successful indexing requires no warning.
    return {}

@sensitive_variables("token")
def load_canvas_context(user, *, sync_all_assignments=False, load_upcoming=True):
    """Check the connection and load Canvas data for the student."""
    assignments = []
    unavailable_message = ""
    connection_expired = False
    connection_missing = False
    connection = CanvasConnection.objects.filter(user=user).first()
    graded_context = {}

    if connection is None:
        connection_missing = True
    elif not connection.is_valid:
        connection_expired = True
    elif refusal := reserve_or_explain(user, CANVAS):
        unavailable_message = refusal
    else:
        try:
            try:
                origins_match = canvas_origin(connection.canvas_url) == canvas_origin(
                    canvas_base_url()
                )
            except ValueError:
                origins_match = False
            if not origins_match:
                raise SavedTokenError("The configured Canvas host changed.")

            token = connection.get_token()
            with requests.Session() as session:
                courses = cached_courses(connection, token, session, list_courses)
                if load_upcoming:
                    assignments = list_upcoming_assignments(token, courses, session=session)
                    graded_context = recently_graded_context(token, courses, session)
                if sync_all_assignments:
                    try:
                        sync_canvas_assignments_if_needed(
                            user,
                            courses,
                            connection,
                            partial(
                                list_all_assignments,
                                token,
                                courses,
                                session=session,
                            ),
                        )
                    except CanvasAuthenticationError:
                        raise
                    except Exception:  # pylint: disable=broad-exception-caught
                        graded_context["assignment_sync_error"] = (
                            "Unable to sync Canvas assignments. Please try again."
                        )
                    # Index searchable course content independently of assignments.
                    graded_context.update(
                        _index_course_content(
                            user,
                            token,
                            courses,
                            connection,
                            session,
                        )
                    )
            now = timezone.now()
            for assignment in assignments:
                assignment["priority"] = priority(
                assignment["due_date"],
                assignment["submitted"],
                now,
            )
        except (CanvasAuthenticationError, SavedTokenError):
            connection.is_valid = False
            connection.save(update_fields=["is_valid", "updated_at"])
            connection_expired = True
        except (CanvasAPIError, ImproperlyConfigured):
            unavailable_message = "Unable to load upcoming assignments. Please try again."

    return {
        "assignments": assignments,
        "canvas_connection_expired": connection_expired,
        "canvas_connection_missing": connection_missing,
        "assignments_unavailable": (
            bool(unavailable_message) or connection_expired or connection_missing
        ),
        "assignments_unavailable_message": unavailable_message,
        **graded_context,
    }

@login_required
def search_assignments(request):
    """Search locally indexed Canvas assignments and course content."""

# Validate and normalize the submitted search term.
    form = AssignmentSearchForm(request.GET)
    search_term = ""
    search_error = ""

    # Initialize the combined search results.
    search_results = []
    search_ran = False

    # Only perform searches when the submitted input is valid.
    if form.is_valid():
        search_term = form.cleaned_data["q"]
    else:
        search_error = form.errors["q"][0]

    if search_term:
        search_ran = True

        # Search synchronized assignments belonging to the student.
        assignments = Assignment.objects.filter(
            user=request.user,
            sync_state="synced",
        ).filter(
            Q(title__icontains=search_term)
            | Q(description__icontains=search_term)
        ).order_by("course", "title")

        # Retrieve the student's Canvas connection for assignment links.
        connection = CanvasConnection.objects.filter(
            user=request.user,
        ).first()

        # Convert matching assignments into the shared result format.
        for assignment in assignments:
            canvas_url = None

            if connection is not None:
                canvas_url = (
                    f"{connection.canvas_url.rstrip('/')}"
                    f"/courses/{assignment.canvas_course_id}"
                    f"/assignments/{assignment.canvas_assignment_id}"
                )

            search_results.append(
                {
                    "assignment": assignment,
                    "title": assignment.title,
                    "course": assignment.course,
                    "content_type": "Assignment",
                    "canvas_url": canvas_url,
                }
            )

        # Search modules by title and pages or announcements
        # by either their title or searchable body content.
        course_content = CourseContent.objects.filter(
            user=request.user,
        ).filter(
            Q(title__icontains=search_term)
            | (
                Q(content_type__in=[
                    CourseContent.ContentType.PAGE,
                    CourseContent.ContentType.ANNOUNCEMENT,
                ])
                & Q(body__icontains=search_term)
            )
        ).order_by("course", "title")

        # Convert matching course content into the shared result format.
        for content in course_content:
            search_results.append(
                {
                    "title": content.title,
                    "course": content.course,
                    "content_type": content.get_content_type_display(),
                    "canvas_url": content.canvas_url,
                }
            )

        # Preserve consistent alphabetical ordering across content types.
        search_results.sort(
            key=lambda result: (
                result["course"].casefold(),
                result["title"].casefold(),
            )
        )

    # Render the existing search page with the combined results.
    return render(
        request,
        "assignments/search_assignments.html",
        {
            "search_term": search_term,
            "search_error": search_error,
            "search_ran": search_ran,
            "search_results": search_results,
            "form": form,
        },
    )

@login_required
def assignment_list(request):
    """Show the signed-in student's current upcoming Canvas assignments."""
    context = load_canvas_context(request.user, sync_all_assignments=True)
    if not context["assignments_unavailable"]:
        assignments_by_id = {
            item["canvas_assignment_id"]: item for item in context["assignments"]
        }
        for assignment in assignments_by_id.values():
            assignment["attachments"] = []
            assignment["estimated_effort_minutes"] = None
            assignment["effort_estimate_source"] = None
        
        # Load existing local Assignment rows only.
        # This does not create database records just from viewing the page.
        local_assignments = Assignment.objects.filter(
            user=request.user,
            canvas_assignment_id__in=assignments_by_id,
        )

        # Merge saved effort-estimate information into the Canvas dictionaries.
        for local_assignment in local_assignments:
            canvas_assignment = assignments_by_id.get(
                local_assignment.canvas_assignment_id
            )

            if canvas_assignment is not None:
                canvas_assignment["estimated_effort_minutes"] = (
                    local_assignment.estimated_effort_minutes
                )
                canvas_assignment["effort_estimate_source"] = (
                    local_assignment.effort_estimate_source
                )
        # Django supplies model managers dynamically.
        attachments = Attachment.objects.filter(  # pylint: disable=no-member
            user=request.user,
            assignment__canvas_assignment_id__in=assignments_by_id,
        ).select_related("study_file", "assignment").order_by("study_file__uploaded_at")
        for attachment in attachments:
            assignments_by_id[attachment.assignment.canvas_assignment_id]["attachments"].append(
                attachment
            )
    context.update(this_week_context(request.user, context, timezone.localdate()))
    return render(request, "assignments/assignment_list.html", context)


@login_required
@require_POST
def generate_study_plan(request):
    """Generate a study plan for the signed-in student's submitted assignments."""
    raw_assignment_ids = request.POST.getlist("assignment_ids")
    if any(
        not value.isascii() or not value.isdecimal() or len(value) > 19
        for value in raw_assignment_ids
    ):
        messages.error(request, "Select valid assignments.")
        return redirect("availability:list")

    assignment_ids = [int(value) for value in raw_assignment_ids]
    if any(
        assignment_id < 1 or assignment_id > MAX_ASSIGNMENT_PRIMARY_KEY
        for assignment_id in assignment_ids
    ):
        messages.error(request, "Select valid assignments.")
        return redirect("availability:list")

    try:
        generate_plan(request.user, assignment_ids)
    except StudyPlanError as error:
        messages.error(request, str(error))
        return redirect("availability:list")
    return redirect(f"{reverse('availability:list')}?date=")


@login_required
@require_POST
def upload_attachments(request, course_id, assignment_id):
    """Attach a validated file batch to the student's live Canvas assignment."""
    files = request.FILES.getlist("files")
    try:
        validate_batch(request.user, files)
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return redirect("assignment_list")

    context = load_canvas_context(request.user)
    if context["assignments_unavailable"]:
        messages.error(request, "Unable to load Canvas assignments. Please reconnect or try again.")
        return redirect("assignment_list")

    assignment = next((
        item for item in context["assignments"]
        if item["canvas_assignment_id"] == assignment_id
        and item["canvas_course_id"] == course_id
    ), None)
    if assignment is None:
        raise Http404("Assignment not found")

    try:
        save_attachments(request.user, assignment, files)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    # Production S3 storage raises botocore errors beyond OSError.
    except Exception:  # pylint: disable=broad-exception-caught
        messages.error(request, "Unable to upload files. Please try again.")
    else:
        messages.success(request, "Files attached successfully.")
    return redirect("assignment_list")


@login_required
@require_GET
def open_attachment(request, attachment_id):
    """Download an owned attachment without exposing a public storage URL."""
    attachment = get_object_or_404(Attachment, pk=attachment_id, user=request.user)
    study_file = attachment.study_file
    try:
        # S3 opens lazily, so check for a missing object before starting a response.
        if not study_file.file.storage.exists(study_file.file.name):
            raise FileNotFoundError("Stored attachment is missing")
        stored_file = study_file.file.open("rb")
        try:
            # FileResponse seeks to set Content-Length, which is when S3 fetches the object.
            # ponytail: The dyno streams the bytes (max 25 MiB); signed URLs are the upgrade.
            return FileResponse(
                stored_file, as_attachment=True, filename=study_file.original_name,
            )
        except Exception:
            stored_file.close()
            raise
    # Storage backends raise provider-specific exceptions beyond OSError.
    except Exception:  # pylint: disable=broad-exception-caught
        logger.exception("Unable to open attachment %s", attachment_id)
        messages.error(request, "Unable to open file. Please try again.")
        return redirect("assignment_list")


@login_required
@require_http_methods(["GET", "POST"])
def remove_attachment(request, attachment_id):
    """Confirm removal, then unlink the attachment and clean up unreferenced files."""
    attachment = get_object_or_404(Attachment, pk=attachment_id, user=request.user)
    if request.method == "POST":
        remove_attachment_record(attachment)
        messages.success(request, "File removed.")
        return redirect("assignment_list")
    return render(request, "assignments/remove_attachment.html", {"attachment": attachment})
    
@login_required
@require_http_methods(["GET", "POST", "HEAD", "OPTIONS"])
def edit_effort_estimate(request, course_id, assignment_id):
    """Allow a student to set or update an assignment effort estimate."""

    quota_reached = None
    quota_status_unavailable = False

    if request.method == "OPTIONS":
        return HttpResponse(headers={"Allow": "GET, POST, HEAD, OPTIONS"})

    if request.method == "POST":
        action = request.POST.get("action")
        if action not in ("manual", "automatic"):
            return HttpResponseBadRequest("A supported action is required.")

    # First look for an existing local Assignment owned by this student.
    local_assignment = Assignment.objects.filter(
        user=request.user,
        canvas_course_id=course_id,
        canvas_assignment_id=assignment_id,
    ).first()

    # If the student does not already have a local Assignment row,
    # verify the requested assignment against their live Canvas data.
    if local_assignment is None:
        context = load_canvas_context(request.user)

        # Do not create a new local row when Canvas data cannot be loaded.
        if context["assignments_unavailable"]:
            messages.error(
                request,
                "Unable to load Canvas assignments. Please reconnect or try again.",
            )
            return redirect("assignment_list")

        # Find the requested Canvas assignment using both stable identifiers.
        canvas_assignment = next(
            (
                item
                for item in context["assignments"]
                if item["canvas_assignment_id"] == assignment_id
                and item["canvas_course_id"] == course_id
            ),
            None,
        )

        # Reject an assignment that is not present in this student's Canvas data.
        if canvas_assignment is None:
            raise Http404("Assignment not found")

    else:
        # Build the display information from the existing local Assignment.
        # This avoids requiring Canvas just to edit an already saved estimate.
        canvas_assignment = {
            "title": local_assignment.title,
            "course_name": local_assignment.course,
            "due_date": local_assignment.due_date,
            "description": local_assignment.description,
            "canvas_course_id": local_assignment.canvas_course_id,
            "canvas_assignment_id": local_assignment.canvas_assignment_id,
            "estimated_effort_minutes": local_assignment.estimated_effort_minutes,
            "effort_estimate_source": local_assignment.effort_estimate_source,
        }

    # Handle a submitted manual estimate.
    if request.method == "POST":

        # Handle only explicit state-changing POST actions.
        action = request.POST["action"]

        if action == "automatic" and not is_eligible_for_automatic_estimate(
            canvas_assignment.get("title"),
            canvas_assignment.get("due_date"),
            canvas_assignment.get("description"),
        ):
            messages.info(
                request,
                "Automatic estimation was unavailable. Please enter an estimate manually.",
            )
            form = EffortEstimateForm(instance=local_assignment)
            canvas_assignment["estimated_effort_minutes"] = (
                local_assignment.estimated_effort_minutes
                if local_assignment is not None
                else None
            )
            canvas_assignment["effort_estimate_source"] = (
                local_assignment.effort_estimate_source
                if local_assignment is not None
                else None
            )

        elif action == "manual":
            # If no local row exists yet, create an unsaved Assignment
            # from the verified Canvas snapshot.
            if local_assignment is None:
                local_assignment = Assignment(
                    user=request.user,
                    canvas_course_id=course_id,
                    canvas_assignment_id=assignment_id,
                    title=canvas_assignment["title"],
                    course=canvas_assignment["course_name"],
                    due_date=canvas_assignment["due_date"],
                    description=canvas_assignment.get("description"),
                )

            # Bind the submitted estimate to the local Assignment.
            form = EffortEstimateForm(
                request.POST,
                instance=local_assignment,
            )

            # Save a valid student-entered estimate.
            if form.is_valid():
                updated_assignment = form.save(commit=False)

                # Record that the student manually entered or changed the value.
                updated_assignment.effort_estimate_source = "manual"

                # Save the new local row or update the existing one.
                updated_assignment.save()

                return redirect("assignment_list")

        elif action == "automatic":
            try:
                quota_reserved = reserve_call(request.user, AI)
            except UsageBudgetUnavailable:
                messages.error(
                    request,
                    "Automatic estimation is temporarily unavailable because "
                    "usage could not be verified.",
                )
                form = EffortEstimateForm(instance=local_assignment)
                quota_reached = True
                quota_status_unavailable = True
            else:
                if not quota_reserved:
                    messages.error(
                        request,
                        "Automatic estimation limit reached. Please try again "
                        "later or enter an estimate manually.",
                    )
                    form = EffortEstimateForm(instance=local_assignment)
                    quota_reached = True
                else:
                    if local_assignment is None:
                        local_assignment = Assignment(
                            user=request.user,
                            canvas_course_id=course_id,
                            canvas_assignment_id=assignment_id,
                            title=canvas_assignment["title"],
                            course=canvas_assignment["course_name"],
                            due_date=canvas_assignment["due_date"],
                            description=canvas_assignment.get("description"),
                        )
                        local_assignment.save()

                    try:
                        estimate = estimate_and_save_assignment_effort(
                            assignment=local_assignment,
                            assignment_information=canvas_assignment.get(
                                "description"
                            ),
                        )
                        if estimate is not None:
                            return redirect("assignment_list")
                        messages.info(
                            request,
                            "Automatic estimation was unavailable. Please "
                            "enter an estimate manually.",
                        )
                    except AIInferenceError:
                        messages.error(
                            request,
                            "Automatic estimation is unavailable. Please "
                            "enter an estimate manually.",
                        )

                    canvas_assignment["estimated_effort_minutes"] = (
                        local_assignment.estimated_effort_minutes
                    )
                    canvas_assignment["effort_estimate_source"] = (
                        local_assignment.effort_estimate_source
                    )
                    form = EffortEstimateForm(instance=local_assignment)

    else:
        # GET rendering is read-only. Existing estimates are displayed from
        # the local Assignment; missing estimates remain missing.
        canvas_assignment["estimated_effort_minutes"] = (
            local_assignment.estimated_effort_minutes
            if local_assignment is not None
            else None
        )
        canvas_assignment["effort_estimate_source"] = (
            local_assignment.effort_estimate_source
            if local_assignment is not None
            else None
        )

        if local_assignment is not None:
            form = EffortEstimateForm(instance=local_assignment)
        else:
            form = EffortEstimateForm()

    if quota_reached is None:
        quota_reached, quota_status_unavailable = budget_status(request.user, AI)

    # Display the manual effort-estimate form.
    return render(
        request,
        "assignments/edit_effort_estimate.html",
        {
            "form": form,
            "assignment": canvas_assignment,
            "quota_reached": quota_reached,
            "quota_status_unavailable": quota_status_unavailable,
            "ai_budget_message": (
                budget_message(request.user, AI)
                if quota_reached and not quota_status_unavailable
                else ""
            ),
        },
    )
