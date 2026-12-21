"""Durable control state. The append-only audit log is also the ordered trace."""

from django.db import models

from accounts.models import Company
from agents.models import Agent


class Connection(models.Model):
    """One independently revocable credential and tool policy per registered agent."""

    agent = models.OneToOneField(Agent, on_delete=models.PROTECT)
    digest = models.CharField(max_length=64, unique=True, null=True)  # noqa: DJ001 - revoked keys
    policy = models.JSONField(default=dict)

    def __str__(self) -> str:
        return f"Connection for agent {self.agent_id}"


class Run(models.Model):
    """Company-scoped progress. Raw conversations stay with the caller."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    agent = models.ForeignKey(Agent, on_delete=models.PROTECT)
    trace = models.UUIDField()
    context = models.JSONField()
    status = models.CharField(max_length=20, default="running")
    checkpoint = models.CharField(max_length=80, blank=True)
    waiting = models.JSONField(default=dict)
    feedback = models.JSONField(default=dict)
    calls = models.PositiveIntegerField(default=0)
    inputs = models.PositiveBigIntegerField(default=0)
    outputs = models.PositiveBigIntegerField(default=0)
    usd = models.DecimalField(max_digits=24, decimal_places=12, default=0)
    priced = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("agent", "trace"), name="runtime_one_trace")]

    def __str__(self) -> str:
        return str(self.trace)


class Ticket(models.Model):
    """A human-authorized, create-only internal incident with a stable business key."""

    run = models.ForeignKey(Run, on_delete=models.PROTECT)
    agent = models.ForeignKey(Agent, on_delete=models.PROTECT)
    reference = models.UUIDField()
    category = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("agent", "reference"), name="runtime_one_ticket")
        ]

    def __str__(self) -> str:
        return str(self.reference)
