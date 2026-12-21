"""Shopify shops and the runs that handle their orders."""

from typing import Any

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from accounts.models import Company, NoBulkUpdate, validate_company_unchanged
from agents.models import Agent


class ShopQuerySet(NoBulkUpdate, models.QuerySet["Shop"]):
    """Shops can only be changed one at a time, with `save()`."""


class Shop(models.Model):
    """A Shopify shop of one company. Its orders go to one of the company's agents."""

    company = models.ForeignKey(
        Company, on_delete=models.PROTECT, related_name="shops", verbose_name=_("company")
    )
    agent = models.ForeignKey(
        Agent, on_delete=models.PROTECT, related_name="shops", verbose_name=_("agent")
    )
    domain = models.CharField(
        _("domain"), max_length=255, unique=True, help_text=_("For example x.myshopify.com")
    )

    objects = ShopQuerySet.as_manager()

    class Meta:
        verbose_name = _("shop")
        verbose_name_plural = _("shops")

    def __str__(self) -> str:
        return self.domain

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Check every field on every save, not only in forms."""
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        """Reject a move to another company, and an agent that belongs to another company."""
        validate_company_unchanged(self, self.company_id)
        if self.agent.company_id != self.company_id:
            raise ValidationError({"agent": gettext("The agent must belong to the same company.")})


class Status(models.TextChoices):
    """Where a run stands. Everything except RUNNING is final.

    HELD: the rules engine sent the order to the inbox. STOPPED: the agent was paused, and
    the order is in the inbox with the reason "agent paused".
    """

    RUNNING = "running"
    ALLOWED = "allowed"
    HELD = "held", "Held for approval"
    STOPPED = "stopped"


class Run(models.Model):
    """One order handled by an agent. An order has at most one run.

    Only the order ID is kept. `services.start_run` creates runs; `services.finish_run`
    closes them.
    """

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="runs")
    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name="runs")
    agent = models.ForeignKey(Agent, on_delete=models.PROTECT, related_name="runs")
    order_id = models.PositiveBigIntegerField()
    status = models.CharField(max_length=7, choices=Status.choices, default=Status.RUNNING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=("company", "shop", "order_id"), name="one_run_per_order"
            ),
        )

    def __str__(self) -> str:
        return f"Run for order {self.order_id}"
