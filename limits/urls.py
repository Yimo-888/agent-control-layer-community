"""Routes for the limit settings screen."""

from django.urls import path

from limits.views import AgentLimits

urlpatterns = [
    path("agents/<int:pk>/limits/", AgentLimits.as_view(), name="agent-limits"),
]
