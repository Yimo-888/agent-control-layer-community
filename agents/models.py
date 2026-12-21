"""AI agents that a company registers and controls."""

from typing import Any

from django.db import models

from accounts.models import (
    Company,
    HasOrderLimit,
    NoBulkUpdate,
    Team,
    validate_company_unchanged,
    validate_team,
)


class AgentQuerySet(NoBulkUpdate, models.QuerySet["Agent"]):
    """Agents can only be changed one at a time, with `save()`."""


class Status(models.TextChoices):
    """Whether an agent may start new runs."""

    ACTIVE = "active"
    PAUSED = "paused"


class Agent(HasOrderLimit):
    """An AI agent that belongs to one company. Only an active agent may start a run.

    A new agent is paused until an admin resumes it.
    """

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="agents")
    team = models.ForeignKey(
        Team, on_delete=models.SET_NULL, null=True, blank=True, related_name="agents"
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.PAUSED)

    objects = AgentQuerySet.as_manager()

    class Meta:
        ordering = ("name",)
        constraints = (
            models.UniqueConstraint(
                fields=("company", "name"), name="unique_agent_name_per_company"
            ),
        )

    def __str__(self) -> str:
        return self.name

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Run `clean` on every save, not only in forms."""
        self.clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        """Reject a team that belongs to another company."""
        validate_team(self.team, self.company_id)
        validate_company_unchanged(self, self.company_id)
