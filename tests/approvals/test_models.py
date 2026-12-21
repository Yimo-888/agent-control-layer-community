from collections.abc import Callable
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.models import BulkUpdateError
from agents.models import Agent
from approvals.models import Approval, Status
from limits.services import Decision
from tests.approvals.conftest import make_approval


def test_new_approval_is_pending_and_named_after_its_order(approval: Approval) -> None:
    assert approval.status == Status.PENDING
    assert str(approval) == "Order 1001"


def test_approval_cannot_use_an_agent_of_another_company(agent: Agent, other_agent: Agent) -> None:
    with pytest.raises(ValidationError, match="must belong to the same company"):
        Approval.objects.create(
            company=agent.company,
            agent=other_agent,
            order_ref="1001",
            amount=Decimal(1),
            currency="USD",
            reason=Decision.NO_LIMIT,
        )


@pytest.mark.parametrize(
    "field",
    [{"amount": "-0.01"}, {"amount": "1.005"}, {"amount": "NaN"}, {"currency": "DOLLARS"}],
    ids=["negative", "3 places", "not a number", "long currency"],
)
def test_approval_with_an_invalid_amount_or_currency_is_refused(
    agent: Agent, field: dict[str, str]
) -> None:
    with pytest.raises(ValidationError):
        make_approval(agent, **field)
    assert not Approval.objects.exists()


def test_approval_cannot_have_the_reason_allow(approval: Approval) -> None:
    approval.reason = Decision.ALLOW
    with pytest.raises(ValidationError):
        approval.save()


@pytest.mark.parametrize(
    "change",
    [
        lambda: Approval.objects.update(status=Status.APPROVED),
        lambda: Approval.objects.bulk_update(list(Approval.objects.all()), ["status"]),
    ],
    ids=["update", "bulk_update"],
)
def test_bulk_changes_that_skip_save_are_refused(
    approval: Approval, change: Callable[[], object]
) -> None:
    with pytest.raises(BulkUpdateError), transaction.atomic():
        change()
    assert Approval.objects.get().status == Status.PENDING
