"""The limit settings screen of one agent."""

from functools import cached_property
from typing import Any

from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext
from django.views.generic import FormView

from accounts.models import Role
from accounts.views import CompanyMixin
from agents.models import Agent
from audit.models import AuditEntry
from limits.forms import LimitForm
from limits.services import Holder, limit_for, set_limit

LEVELS = {
    "accounts.company": "Company",
    "accounts.team": "Team",
    "agents.agent": "Agent",
    "accounts.user": "Person",
}


def _level(holder: Holder) -> str:
    return LEVELS[holder._meta.label_lower]


def _key(holder: Holder) -> str:
    return f"{holder._meta.label_lower}-{holder.pk}"


class AgentLimits(CompanyMixin, FormView[LimitForm]):
    """Show and change the limits that apply to one of the company's agents. Admins only."""

    model = Agent
    form_class = LimitForm
    template_name = "limits/agent_limits.html"

    @cached_property
    def agent(self) -> Agent:
        """Load the agent with its team and company, as `limit_for` needs it."""
        agents = self.get_queryset().select_related("team", "company")
        agent: Agent = get_object_or_404(agents, pk=self.kwargs["pk"])
        return agent

    @cached_property
    def holders(self) -> list[Holder]:
        """Return what this screen shows and changes: the agent's levels and the approvers."""
        agent = self.agent
        approvers = agent.company.users.filter(role=Role.APPROVER, is_active=True)
        levels = (agent.company, agent.team, agent, *approvers.order_by("username"))
        return [holder for holder in levels if holder is not None]

    def get_form_kwargs(self) -> dict[str, Any]:
        """Offer this agent's levels, and start on the agent's own level and limit."""
        levels = [(_key(holder), f"{gettext(_level(holder))}: {holder}") for holder in self.holders]
        initial = {"level": _key(self.agent), "order_limit": self.agent.order_limit}
        return super().get_form_kwargs() | {"levels": levels, "initial": initial}

    def form_valid(self, form: LimitForm) -> HttpResponse:
        """Change the chosen limit with `set_limit`, then show the screen again."""
        holder = {_key(holder): holder for holder in self.holders}[form.cleaned_data["level"]]
        amount = None if "reset" in self.request.POST else form.cleaned_data["order_limit"]
        set_limit(holder, amount, self.request.user)
        return redirect("agent-limits", self.agent.pk)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the levels, the effective limit and the company's latest limit changes."""
        limit, source = limit_for(self.agent)
        changes = AuditEntry.objects.filter(company=self.company, action="limit changed")
        return super().get_context_data(**kwargs) | {
            "agent": self.agent,
            "rows": [(_level(holder), holder) for holder in self.holders],
            "limit": limit,
            "source": source,
            "source_level": _level(source) if source else "",
            "changes": [(LEVELS[e.target_type], e) for e in changes.select_related("actor")[:10]],
        }
