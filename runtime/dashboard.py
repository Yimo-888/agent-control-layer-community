"""Read-only company activity and priced usage, grouped independently to avoid double counts."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Count, Max, Q, Sum
from django.utils.timezone import now as current_time

from accounts.models import Company
from runtime.models import Run, UsageEvent


@dataclass(frozen=True)
class Cost:
    """An exact subtotal of priced events, absent if there are none."""

    usd: Decimal | None
    unpriced: int

    @property
    def display(self) -> str:
        """Round only for this view, keeping small charges distinct from free calls."""
        if self.usd is None or (self.unpriced and self.usd == 0):
            return ""
        if 0 < self.usd < Decimal("0.01"):
            return "<$0.01"
        return f"${self.usd:,.2f}"


def _costs(company: Company, now: datetime) -> dict[int, Cost]:
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    following = (start + timedelta(days=32)).replace(day=1)
    events = UsageEvent.objects.filter(
        company=company,
        run__company=company,
        run__agent__company=company,
        occurred_at__gte=start,
        occurred_at__lt=following,
    )
    rows = events.values("run__agent_id").annotate(
        usd_total=Sum("usd"), unpriced=Count("pk", filter=Q(pricing_status="unpriced"))
    )
    return {row["run__agent_id"]: Cost(row["usd_total"], row["unpriced"]) for row in rows}


def dashboard(company: Company) -> dict[str, Any]:
    """Use the same UTC cutoffs for all agents. Each query covers the entire company."""
    now = current_time().astimezone(UTC)
    week = now - timedelta(days=7)
    runs = Run.objects.filter(company=company, agent__company=company)
    recent = Q(created_at__gte=week, created_at__lte=now)
    failed = Q(status__in=("failed", "stopped"))
    succeeded = Q(status="succeeded")
    grouped = runs.values("agent_id").annotate(
        last=Max("updated_at"),
        running=Count("pk", filter=Q(status="running")),
        waiting=Count("pk", filter=Q(status="waiting")),
        incidents=Count("pk", filter=failed & Q(updated_at__gte=week, updated_at__lte=now)),
        starts=Count("pk", filter=recent),
        finished=Count("pk", filter=recent & (succeeded | failed)),
        successes=Count("pk", filter=recent & succeeded),
    )
    stats = {row["agent_id"]: row for row in grouped}
    costs = _costs(company, now)
    priced = [cost.usd for cost in costs.values() if cost.usd is not None]
    agents = []
    for agent in company.agents.all():
        counts = stats.get(agent.pk)
        rate = None
        if counts and counts["finished"]:
            rate = 100 * counts["successes"] / counts["finished"]
        agents.append(
            {
                "agent": agent,
                "last": counts["last"] if counts else None,
                "starts": counts["starts"] if counts else 0,
                "success_rate": rate,
                "waiting": counts["waiting"] if counts else 0,
                "cost": costs.get(agent.pk),
            }
        )

    activity = runs.select_related("agent")
    # Limit the join to the ten displayed runs, but include calls from earlier months.
    newest = activity.order_by("-updated_at", "-pk")
    own_events = Q(usageevent__company=company)
    rows = newest.filter(pk__in=newest.values("pk")[:10]).annotate(
        event_count=Count("usageevent", filter=own_events),
        known_usd=Sum("usageevent__usd", filter=own_events),
        missing=Count("usageevent", filter=own_events & Q(usageevent__pricing_status="unpriced")),
    )
    latest = []
    for run in rows:
        # Runs started before usage events existed can include audit-only calls.
        if run.calls > run.event_count:
            amount = run.usd if run.calls > run.unpriced_count else None
            cost = Cost(amount, run.unpriced_count)
        else:
            cost = Cost(run.known_usd, run.missing)
        latest.append((run, cost))
    return {
        "now": now,
        "minute_ago": now - timedelta(minutes=1),
        "stale_before": now - timedelta(minutes=30),
        "waiting_runs": activity.filter(status="waiting").order_by("updated_at", "pk"),
        "latest": latest,
        "running": sum(row["running"] for row in stats.values()),
        "incidents": sum(row["incidents"] for row in stats.values()),
        "cost": Cost(
            sum(priced, Decimal(0)) if priced else None, sum(c.unpriced for c in costs.values())
        ),
        "agents": agents,
    }
