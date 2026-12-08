"""Views for creating and updating student availability."""
from datetime import datetime, time, timedelta

#imports for user login, html templates, availability form, and model.
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.utils import timezone
from assignments.models import Assignment
from assignments.views import load_canvas_context
from study_plan.selectors import study_plan_context  # pylint: disable=import-error
from study_plan.out_of_date import (  # pylint: disable=import-error
    discard_out_of_date_plans,
    out_of_date_reasons,
)
from .forms import AvailabilityForm, PlanningAssignmentFilterForm
from .models import Availability
from .week_grid import GRID_LABELS, save_week, week_grid

@login_required
def availability_list(request):
    """display and create availability entries for logged-in student."""
    #get only availability records belonging to current user.
    availability_entries = Availability.objects.filter( # pylint: disable=no-member
        user=request.user
    ).order_by("date", "start_time")

    #if student submitted form validate and save
    if request.method =="POST":
        form = AvailabilityForm(request.POST)
        #only save if validation passes
        if form.is_valid():
            availability = form.save(commit=False)
            #attach logged-in student to new record.
            availability.user = request.user
            #save completed record to database
            availability.save()
            #redirect to page after saving
            return redirect("availability:list")

    else:
        #display empty form when page is first opened
        form = AvailabilityForm()

    canvas_context = load_canvas_context(
        request.user, sync_all_assignments=True, load_upcoming=False
    )
    planning_assignments_unavailable = bool(
        canvas_context["assignments_unavailable"]
        or canvas_context.get("assignment_sync_error")
    )
    local_today = timezone.localdate()
    local_timezone = timezone.get_current_timezone()
    window_start = timezone.make_aware(
        datetime.combine(local_today, time.min),
        local_timezone,
    )
    window_end = timezone.make_aware(
        datetime.combine(local_today + timedelta(days=14), time.min),
        local_timezone,
    )
    all_planning_assignments = Assignment.objects.filter(
        user=request.user,
        sync_state="synced",
    )
    planning_assignments = all_planning_assignments

    filter_form = PlanningAssignmentFilterForm(request.GET)
    raw_due_from = request.GET.get("due_from")
    raw_due_to = request.GET.get("due_to")
    date_filter_submitted = raw_due_from is not None or raw_due_to is not None
    no_due_date = False
    assignment_filter_error = ""
    form_valid = filter_form.is_valid()
    # Fields that passed validation stay in cleaned_data, so the filter box
    # keeps what the student typed when only another field was rejected.
    query = filter_form.cleaned_data.get("q", "")
    course = filter_form.cleaned_data.get("course", "")

    if form_valid:
        no_due_date = filter_form.cleaned_data["no_due_date"] == "1"

        if query:
            planning_assignments = planning_assignments.filter(
                Q(title__icontains=query) | Q(course__icontains=query)
            )
        if course:
            planning_assignments = planning_assignments.filter(course=course)

        if no_due_date:
            planning_assignments = planning_assignments.filter(due_date__isnull=True)
        elif not date_filter_submitted:
            planning_assignments = planning_assignments.filter(
                due_date__gte=window_start,
                due_date__lt=window_end,
            )
        else:
            start_bound = filter_form.cleaned_data.get("start_bound")
            end_bound = filter_form.cleaned_data.get("end_bound")
            if start_bound is not None:
                planning_assignments = planning_assignments.filter(
                    due_date__gte=start_bound,
                )
            if end_bound is not None:
                planning_assignments = planning_assignments.filter(
                    due_date__lt=end_bound,
                )
    else:
        assignment_filter_error = next(iter(filter_form.errors.values()))[0]
        planning_assignments = planning_assignments.none()

    planning_assignments = planning_assignments.order_by("due_date", "title", "pk")
    planning_courses = all_planning_assignments.values_list(
        "course", flat=True
    ).distinct().order_by("course")
    default_due_to = local_today + timedelta(days=13)

    #render availability page with form and saved entries
    return render(
        request,
        "availability/availability_list.html",
        {
            "form": form,
            "availability_entries": availability_entries,
            **canvas_context,
            "planning_assignments": planning_assignments,
            "planning_assignments_unavailable": planning_assignments_unavailable,
            "planning_courses": planning_courses,
            "assignment_query": query,
            "assignment_course_filter": course,
            "assignment_due_from": (
                raw_due_from if raw_due_from is not None else local_today.isoformat()
            ),
            "assignment_due_to": (
                raw_due_to if raw_due_to is not None else default_due_to.isoformat()
            ),
            "assignment_no_due_date": no_due_date,
            "assignment_filter_error": assignment_filter_error,
            "assignment_filters_active": bool(
                query or course or date_filter_submitted or no_due_date
            ),
            "week_grid": week_grid(request.user, timezone.localdate()),
            "grid_labels": GRID_LABELS,
            "out_of_date_reasons": out_of_date_reasons(request.user, timezone.now()),
            #study plan section; ?date= picks one day
            **study_plan_context(request.user, request.GET.get("date")),
        },
    )


@login_required
@require_POST
def availability_save_week(request):
    """Save the grid's ticked blocks for this week, then show the page again."""
    save_week(request.user, timezone.localdate(), request.POST.getlist("block"))
    return redirect("availability:list")


@login_required
@require_POST
def availability_discard_out_of_date(request):
    """Delete the plans the warning showed that still no longer fit, then show the page again."""
    discard_out_of_date_plans(request.user, timezone.now(), request.POST.getlist("plan"))
    return redirect("availability:list")


@login_required
def availability_edit(request, availability_id):
    """allow change to availability"""
    #find requested record, but only if it belonds to logged-in user.
    availability = get_object_or_404(
        Availability,
        id=availability_id,
        user=request.user,
    )
    #if student submitted changes, validate them
    if request.method == "POST":
        form = AvailabilityForm(
            request.POST,
            instance=availability,
        )
        #save updated record if values are valid.
        if form.is_valid():
            form.save()

            #return to availability page.
            return redirect("availability:list")
    else:
        #pre-fill form with existing values
        form = AvailabilityForm(instance=availability)

    #render edit page.
    return render(
        request,
        "availability/availability_edit.html",
        {
            "form": form,
            "availability": availability,
        },
    )
