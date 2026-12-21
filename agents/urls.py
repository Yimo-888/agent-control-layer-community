"""Routes for agents."""

from django.urls import path

from agents import views
from agents.models import Status

urlpatterns = [
    path("agents/", views.AgentList.as_view(), name="agent-list"),
    path("agents/add/", views.AgentCreate.as_view(), name="agent-add"),
    path("agents/<int:pk>/", views.AgentUpdate.as_view(), name="agent-edit"),
    path(
        "agents/<int:pk>/pause/",
        views.AgentStatus.as_view(status=Status.PAUSED),
        name="agent-pause",
    ),
    path(
        "agents/<int:pk>/resume/",
        views.AgentStatus.as_view(status=Status.ACTIVE),
        name="agent-resume",
    ),
]
