"""
URL configuration for canvas_plus project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path
from django.conf import settings


from .views import landing


def health_check(request):
    if settings.DEBUG:
        return HttpResponse("App is running in debug mode.", content_type="text/plain")
    return HttpResponse("App is running.", content_type="text/plain")


urlpatterns = [
    path("", landing, name="home"),
    path(settings.ADMIN_URL_PATH, admin.site.urls),
    path('assignments/', include("assignments.urls")),
    path('accounts/', include("accounts.urls")),
    path('courses/', include("courses.urls")),
    path('availability/', include("availability.urls")),
    path('calendar-feed/', include("calendar_feed.urls")),
    path('health/', health_check, name="health_check"),
]
