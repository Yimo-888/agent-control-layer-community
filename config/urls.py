"""Root URL routes."""

from django.contrib import admin
from django.urls import include, path

from config import views

urlpatterns = [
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
