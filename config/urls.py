"""Root URL routes."""

from django.contrib import admin
from django.urls import include, path
from django.views.i18n import set_language

from config import views

urlpatterns = [
    path("language/", set_language, name="set_language"),
    path("admin/", admin.site.urls),
    path("health/", views.health),
    path("", include("accounts.urls")),
    path("", include("audit.urls")),
    path("", include("agents.urls")),
    path("", include("approvals.urls")),
    path("", include("intake.urls")),
    path("", include("limits.urls")),
    path("", include("runtime.urls")),
]
