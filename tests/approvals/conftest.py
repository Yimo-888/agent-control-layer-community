"""Shared fixtures: one pending approval of 150.00 USD in each company."""

from decimal import Decimal

import pytest

from agents.models import Agent
from approvals.models import Approval
from limits.services import Decision


def make_approval(agent: Agent, amount: str | None = "150.00", currency: str = "USD") -> Approval:
    """Create a pending approval for an order that was over the limit. None: no amount."""
    return Approval.objects.create(
        company=agent.company,
        agent=agent,
        order_ref="1001",
        amount=Decimal(amount) if amount else None,
        currency=currency,
        reason=Decision.OVER_LIMIT,
    )


@pytest.fixture
def approval(agent: Agent) -> Approval:
    return make_approval(agent)


@pytest.fixture
def other_approval(other_agent: Agent) -> Approval:
    return make_approval(other_agent)
