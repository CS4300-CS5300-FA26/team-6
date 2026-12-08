"""URL routes for the accounts app."""
from django.urls import path

from . import views

urlpatterns = [
    path("register/", views.register_view, name="register"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("settings/", views.settings_view, name="settings"),
    path("settings/password/", views.password_change_view, name="password_change"),
    path("settings/disconnect-canvas/", views.disconnect_canvas_view, name="disconnect_canvas"),
    path("settings/delete-account/", views.delete_account_view, name="delete_account"),
]
