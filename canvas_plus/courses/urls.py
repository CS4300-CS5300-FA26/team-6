"""URL routes"""
from django.urls import path
from . import sandbox_views, views

urlpatterns = [
    path("", views.course_list, name="course_list"),
    path("<int:course_id>/", views.course_detail, name="course_detail"),
    path("<int:course_id>/files/<int:file_id>/", views.course_file, name="course_file"),
    path("<int:course_id>/sandbox/", sandbox_views.grade_sandbox, name="grade_sandbox"),
]
