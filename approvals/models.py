"""Orders that wait for a person's decision."""

from typing import Any

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from accounts.models import Company, NoBulkUpdate
from agents.models import Agent
from limits.services import Decision

AGENT_PAUSED = "agent_paused"  # the one reason that does not come from the rules engine
REASONS = [
    *(choice for choice in Decision.choices if choice[0] != Decision.ALLOW),
    (AGENT_PAUSED, "Agent paused"),
]


class ApprovalQuerySet(NoBulkUpdate, models.QuerySet["Approval"]):
    """Approvals can only be changed one at a time, with `save()`."""


class Status(models.TextChoices):
    """Where an approval stands. Approved and rejected are final."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Approval(models.Model):
    """An order that was not allowed to go ahead alone. A person approves or rejects it once.

    The reason is the rules engine's, or "agent paused" for an order of a paused agent.

    In v1 the decision is only recorded. Nothing is written to the shop.
    The amount is empty when the shop's amount could not be read.
    """

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="approvals")
    agent = models.ForeignKey(Agent, on_delete=models.PROTECT, related_name="approvals")
    order_ref = models.CharField(max_length=100)
    amount = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    currency = models.CharField(max_length=3, blank=True)
    reason = models.CharField(max_length=14, choices=REASONS)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ApprovalQuerySet.as_manager()

    class Meta:
        ordering = ("pk",)

    def __str__(self) -> str:
        return f"Order {self.order_ref}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Check every field on every save, not only in forms."""
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        """Reject an agent that belongs to another company."""
        if self.agent.company_id != self.company_id:
            raise ValidationError({"agent": "The agent must belong to the same company."})
