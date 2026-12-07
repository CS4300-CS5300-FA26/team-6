"""Form to create and update availability"""

from datetime import date, datetime, time, timedelta, timezone as dt_timezone

#import forms and model
from django import forms
from django.utils import timezone
from .models import Availability

class AvailabilityForm(forms.ModelForm):
    """form for students to enter or update availability"""
    class Meta:
        """Configure which fields appear in the form."""
        #creates and updates database records.
        model = Availability
        #user selects date, start time, and end time
        #logged-in user will be assigned in view rather than allowing
        #someone to select another's account.
        fields = [
            "date",
            "start_time",
            "end_time",
        ]
        #HTML date/time input controls in browser
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }
    def clean(self):
        #validate time range is logical
        #run Django's built-in validation
        cleaned_data = super().clean()
        #get start and end time after django converted into python objects.
        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")
        availability_date = cleaned_data.get("date")
        #compare only if both times were entered correctly
        if start_time and end_time and end_time <= start_time:
            #validation error so form gets rejected and Django displays message to correct.
            raise forms.ValidationError(
                "End time must be later than start time."
            )

        # Reject dates before today.
        if availability_date and availability_date < timezone.localdate():
            raise forms.ValidationError(
                "Availability cannot be in the past."
            )

        #returns validated data back to django.
        return cleaned_data


class PlanningAssignmentFilterForm(forms.Form):
    """Validate GET query parameters for filtering study-plan assignments."""

    MIN_FILTER_DATE = date(1, 1, 2)
    MAX_FILTER_DATE = date(9999, 12, 30)
    INVALID_DATE_MESSAGE = "Enter valid start and end dates."
    DATE_RANGE_MESSAGE = "Enter dates between 0001-01-02 and 9999-12-30."

    q = forms.CharField(required=False)
    course = forms.CharField(required=False)
    due_from = forms.DateField(
        required=False,
        input_formats=["%Y-%m-%d"],
        error_messages={"invalid": INVALID_DATE_MESSAGE},
    )
    due_to = forms.DateField(
        required=False,
        input_formats=["%Y-%m-%d"],
        error_messages={"invalid": INVALID_DATE_MESSAGE},
    )
    no_due_date = forms.CharField(required=False)

    def clean(self):
        """Convert validated filter dates into timezone-aware bounds."""
        cleaned_data = super().clean()
        local_timezone = timezone.get_current_timezone()
        start_day = cleaned_data.get("due_from")
        end_day = cleaned_data.get("due_to")

        for day in (start_day, end_day):
            if day is not None and not self.MIN_FILTER_DATE <= day <= self.MAX_FILTER_DATE:
                raise forms.ValidationError(self.DATE_RANGE_MESSAGE)

        try:
            if start_day is not None:
                start_bound = timezone.make_aware(
                    datetime.combine(start_day, time.min),
                    local_timezone,
                )
                start_bound.astimezone(dt_timezone.utc)
                cleaned_data["start_bound"] = start_bound
            if end_day is not None:
                end_bound = timezone.make_aware(
                    datetime.combine(end_day + timedelta(days=1), time.min),
                    local_timezone,
                )
                end_bound.astimezone(dt_timezone.utc)
                cleaned_data["end_bound"] = end_bound
        except (OverflowError, ValueError) as exc:
            raise forms.ValidationError(self.DATE_RANGE_MESSAGE) from exc

        return cleaned_data
