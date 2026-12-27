"""Durable control state. The append-only audit log is also the ordered trace."""

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField
from django.db import models
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.models import Company
from agents.models import Agent


class Connection(models.Model):
    """One independently revocable credential and tool policy per registered agent."""

    class ServiceTier(models.TextChoices):
        UNKNOWN = "unknown"
        STANDARD = "standard"

    agent = models.OneToOneField(Agent, on_delete=models.PROTECT)
    digest = models.CharField(max_length=64, unique=True, null=True)  # noqa: DJ001 - revoked keys
    policy = models.JSONField(default=dict)
    default_provider = models.CharField(max_length=80, blank=True)
    service_tier = models.CharField(max_length=8, choices=ServiceTier, default=ServiceTier.UNKNOWN)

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
    unpriced_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("agent", "trace"), name="runtime_one_trace")]

    def __str__(self) -> str:
        return str(self.trace)


class ModelPrice(models.Model):
    """A version of a company's or the shared catalog's USD rates per million tokens."""

    class Source(models.TextChoices):
        IMPORT = "import"
        ADMIN = "admin"
        LEGACY = "legacy"

    company = models.ForeignKey(Company, on_delete=models.PROTECT, null=True)
    provider = models.CharField(max_length=80)
    model = models.CharField(max_length=255)
    source = models.CharField(max_length=10, choices=Source)
    ignored_fields = models.JSONField(default=list, blank=True)
    confirmed_free_for = models.ManyToManyField(Company, related_name="+", blank=True)
    currency = models.CharField(max_length=3, default="USD")
    input_price = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    output_price = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    cache_read_price = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    cache_write_price = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    effective_from = models.DateTimeField(default=timezone.now)
    effective_to = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "model_prices"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(effective_to__isnull=True)
                | models.Q(effective_to__gt=models.F("effective_from")),
                name="runtime_price_valid_dates",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    currency="USD",
                    input_price__gte=0,
                    output_price__gte=0,
                    cache_read_price__gte=0,
                    cache_write_price__gte=0,
                ),
                name="runtime_price_valid_rates",
            ),
            ExclusionConstraint(
                name="runtime_price_no_overlap",
                expressions=[
                    (Coalesce("company", 0, output_field=models.BigIntegerField()), "="),
                    ("provider", "="),
                    ("model", "="),
                    (
                        models.Func(
                            "effective_from",
                            "effective_to",
                            function="TSTZRANGE",
                            output_field=DateTimeRangeField(),
                        ),
                        "&&",
                    ),
                ],
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider} / {self.model}"

    @property
    def needs_free_confirmation(self) -> bool:
        """Zero-only imports require a company admin's decision for this version."""
        return self.source == self.Source.IMPORT and not any(
            (self.input_price, self.output_price, self.cache_read_price, self.cache_write_price)
        )


class UsageEvent(models.Model):
    """One charged or explicitly unpriced model call, recorded alongside the audit entry."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT)
    run = models.ForeignKey(Run, on_delete=models.PROTECT)
    key = models.CharField(max_length=80)
    provider = models.CharField(max_length=80, blank=True)
    model = models.CharField(max_length=255)
    inputs = models.PositiveBigIntegerField()
    outputs = models.PositiveBigIntegerField()
    occurred_at = models.DateTimeField()
    price = models.ForeignKey(ModelPrice, on_delete=models.PROTECT, null=True)
    usd = models.DecimalField(max_digits=24, decimal_places=12, null=True)
    pricing_status = models.CharField(max_length=10)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "key"), name="runtime_one_usage"),
            models.CheckConstraint(
                condition=models.Q(pricing_status="priced", usd__isnull=False, price__isnull=False)
                | models.Q(pricing_status="unpriced", usd__isnull=True),
                name="runtime_usage_price_status",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.run_id} / {self.key}"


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
