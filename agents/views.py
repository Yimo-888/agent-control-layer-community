"""Agent pages: list, add, edit, pause and resume."""

from typing import Any

from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView, UpdateView
from django.views.generic.detail import SingleObjectMixin

from accounts.views import CompanyMixin, UniqueNameMixin
from agents.forms import AgentForm
from agents.models import Agent, Status
from agents.services import may_set_status, set_status


class AgentList(CompanyMixin, ListView[Agent]):
    """List the company's agents."""

    admin_only = False
    model = Agent

    def get_queryset(self) -> QuerySet[Agent]:
        """Load each agent's team in the same query."""
        return super().get_queryset().select_related("team")

    def can_pause(self) -> bool:
        """Tell the template whether to show the pause buttons."""
        return may_set_status(self.request.user, Status.PAUSED)


class AgentEdit(UniqueNameMixin):
    """Shared by the add and edit pages."""

    model = Agent
    form_class = AgentForm
    success_url = reverse_lazy("agent-list")


class AgentCreate(AgentEdit, CreateView[Agent, AgentForm]):
    """Add an agent to the company."""

    template_name = "accounts/form.html"


class AgentUpdate(AgentEdit, UpdateView[Agent, AgentForm]):
    """Change the name, description or team of one of the company's agents."""

    template_name = "accounts/form.html"


class AgentStatus(CompanyMixin, SingleObjectMixin[Agent], View):
    """Pause or resume one of the company's agents. The route sets `status`.

    Open to every role of the company; `set_status` refuses the roles that may not do it.
    """

    admin_only = False
    model = Agent
    status = Status.PAUSED

    def post(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Change the status, record it, and go back to the list."""
        set_status(self.get_object(), self.status, request.user)
        return redirect("agent-list")
