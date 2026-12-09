"""URL routes for the availability application."""

# Import Django's URL path helper and availability views
from django.urls import path
from . import views

#give app namespace so there are no url conflicts
app_name = "availability"  # pylint: disable=invalid-name  # Django looks for this exact name

urlpatterns = [
    #Main page for viewing and creating availability entries.
    path(
        "",
        views.availability_list,
        name="list",
    ),
    #page for editing existing availability
    path(
        "<int:availability_id>/edit/",
        views.availability_edit,
        name="edit",
    ),
    #save the weekly grid's ticked blocks
    path("week/", views.availability_save_week, name="save_week"),
    #delete the study plans the out-of-date warning lists
    path("plans/discard/", views.availability_discard_out_of_date, name="discard_out_of_date"),
]
