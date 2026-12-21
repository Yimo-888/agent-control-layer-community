import json
from decimal import Decimal
from unittest.mock import patch

import pytest
from pytest_django.fixtures import Settings

from accounts.models import User
from agents.models import Status as AgentStatus
from agents.services import set_status
from approvals.models import AGENT_PAUSED, Approval
from audit.models import AuditEntry
from intake.models import Run, Shop, Status
from intake.services import finish_run, read_order, start_run, valid_signature
from intake.tasks import handle_order
from limits.services import Decision, set_limit
from tests.intake.conftest import DOMAIN, ORDER, ORDER_ID, OTHER_DOMAIN, order, sign


def test_signature_made_with_the_app_secret_is_valid() -> None:
    assert valid_signature(ORDER, sign(ORDER))


@pytest.mark.parametrize(
    ("body", "signature"),
    [
        (ORDER, sign(ORDER, "another secret")),
        (ORDER + b" ", sign(ORDER)),
        (ORDER, ""),
        (ORDER, "not base64 é"),
    ],
    ids=["wrong secret", "changed body", "no signature", "not a signature"],
)
def test_any_other_signature_is_invalid(body: bytes, signature: str) -> None:
    assert not valid_signature(body, signature)


def test_no_signature_is_valid_while_the_app_secret_is_empty(settings: Settings) -> None:
    settings.SHOPIFY_APP_SECRET = ""
    assert not valid_signature(ORDER, sign(ORDER, ""))


def test_only_the_order_id_amount_and_currency_are_read() -> None:
    assert "note" in json.loads(ORDER)
    assert read_order(ORDER) == {"order_id": ORDER_ID, "amount": "150.00", "currency": "USD"}


@pytest.mark.parametrize(
    "body",
    [b"not json", b"\xff", b"[]", b"{}", order(id="1001"), order(id=0), order(id=2**63)],
    ids=["not json", "not text", "a list", "no id", "text id", "zero id", "id too large"],
)
def test_body_that_is_not_an_order_is_refused(body: bytes) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 (json raises its own subclass)
        read_order(body)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"total_price": 150}, "amount"),
        ({"total_price": True}, "amount"),
        ({"total_price": None}, "amount"),
        ({"currency": None}, "currency"),
        ({"currency": "DOLLARS"}, "currency"),
        ({"currency": ["USD"]}, "currency"),
    ],
)
def test_amount_or_currency_of_the_wrong_form_is_read_as_empty(
    changes: dict[str, object], field: str
) -> None:
    assert read_order(order(**changes))[field] == ""


def test_new_order_starts_one_running_run_for_the_shops_agent(shop: Shop) -> None:
    run = start_run(DOMAIN, 1001, "150.00", "USD")
    assert run == Run.objects.get()
    assert (run.company, run.shop, run.agent, run.order_id, run.status) == (
        shop.company,
        shop,
        shop.agent,
        1001,
        Status.RUNNING,
    )


def test_run_that_is_still_running_is_returned_again_and_a_finished_one_is_not(shop: Shop) -> None:
    run = start_run(DOMAIN, 1001, "150.00", "USD")
    assert run is not None
    assert start_run(DOMAIN, 1001, "150.00", "USD") == run
    finish_run(run, "1.00", "USD")
    assert start_run(DOMAIN, 1001, "150.00", "USD") is None
    assert Run.objects.count() == 1


@pytest.mark.parametrize("amount", ["150.00", "about 150"])
def test_order_for_a_paused_agent_goes_to_the_inbox_as_agent_paused(
    shop: Shop, admin: User, amount: str
) -> None:
    set_limit(shop.agent, Decimal(1000), admin)
    set_status(shop.agent, AgentStatus.PAUSED, admin)
    assert start_run(DOMAIN, 1001, amount, "USD") is None
    assert Run.objects.get().status == Status.STOPPED
    approval = Approval.objects.get()
    assert (approval.agent, approval.order_ref, approval.reason) == (
        shop.agent,
        "1001",
        AGENT_PAUSED,
    )
    assert approval.amount == (Decimal("150.00") if amount == "150.00" else None)
    assert [entry.action for entry in AuditEntry.objects.order_by("pk")][-2:] == [
        "approval requested",
        "run stopped",
    ]


def test_order_from_an_unknown_shop_is_dropped_and_logged_with_the_shop_domain(
    shop: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    assert start_run("unknown.myshopify.com", 1001, "150.00", "USD") is None
    assert "Order 1001 was dropped" in caplog.text
    assert "'unknown.myshopify.com'" in caplog.text
    assert not Run.objects.exists()


def test_each_shops_order_runs_in_its_own_company(shop: Shop, other_shop: Shop) -> None:
    handle_order(DOMAIN, 1001, "150.00", "USD")
    handle_order(OTHER_DOMAIN, 1001, "150.00", "USD")
    for own in (shop, other_shop):
        assert Run.objects.get(company=own.company).agent == own.agent
        assert Approval.objects.get(company=own.company).agent == own.agent
        assert AuditEntry.objects.filter(company=own.company).count() == 2


def test_order_within_the_limit_is_allowed_and_recorded(shop: Shop, admin: User) -> None:
    set_limit(shop.agent, Decimal("150.00"), admin)
    handle_order(DOMAIN, 1001, "150.00", "USD")
    run = Run.objects.get()
    assert run.status == Status.ALLOWED
    assert not Approval.objects.exists()
    entry = AuditEntry.objects.latest("pk")
    assert (entry.company, entry.actor, entry.action) == (shop.company, None, "run allowed")
    assert (entry.target_type, entry.target_id) == ("intake.run", run.pk)
    assert entry.changes == {"status": {"from": "running", "to": "allowed"}}


@pytest.mark.parametrize(
    ("limit", "amount", "currency", "reason"),
    [
        ("100", "150.00", "USD", Decision.OVER_LIMIT),
        (None, "150.00", "USD", Decision.NO_LIMIT),
        ("1000", "150.00", "EUR", Decision.WRONG_CURRENCY),
        ("1000", "150.00", "", Decision.WRONG_CURRENCY),
    ],
)
def test_order_the_rules_engine_does_not_allow_is_held_for_approval(
    shop: Shop, admin: User, limit: str | None, amount: str, currency: str, reason: Decision
) -> None:
    set_limit(shop.agent, Decimal(limit) if limit else None, admin)
    handle_order(DOMAIN, 1001, amount, currency)
    assert Run.objects.get().status == Status.HELD
    approval = Approval.objects.get()
    assert (approval.agent, approval.order_ref, approval.reason) == (shop.agent, "1001", reason)
    assert (approval.amount, approval.currency) == (Decimal(amount), currency)
    assert [entry.action for entry in AuditEntry.objects.order_by("pk")][-2:] == [
        "approval requested",
        "run held",
    ]


@pytest.mark.parametrize("amount", ["", "abc", "-1.00", "1.005", "NaN", "10000000000000"])
def test_order_with_an_unreadable_amount_goes_to_the_inbox_as_invalid_amount(
    shop: Shop, admin: User, amount: str
) -> None:
    set_limit(shop.agent, Decimal(1000), admin)
    handle_order(DOMAIN, 1001, amount, "USD")
    assert Run.objects.get().status == Status.HELD
    approval = Approval.objects.get()
    assert (approval.amount, approval.reason) == (None, Decision.INVALID_AMOUNT)


@pytest.mark.parametrize("status", AgentStatus)
def test_same_order_handled_twice_makes_one_run_and_one_approval(
    shop: Shop, admin: User, status: AgentStatus
) -> None:
    set_status(shop.agent, status, admin)
    handle_order(DOMAIN, 1001, "150.00", "USD")
    handle_order(DOMAIN, 1001, "150.00", "USD")
    assert Run.objects.count() == 1
    assert Approval.objects.count() == 1
    assert (
        AuditEntry.objects.filter(target_type__in=["intake.run", "approvals.approval"]).count() == 2
    )


def test_run_is_decided_only_once(shop: Shop) -> None:
    run = start_run(DOMAIN, 1001, "150.00", "USD")
    assert run is not None
    finish_run(run, "150.00", "USD")
    finish_run(run, "150.00", "USD")
    assert Approval.objects.count() == 1
    assert AuditEntry.objects.count() == 2


def test_run_is_stopped_when_its_agent_was_paused_after_it_started(shop: Shop, admin: User) -> None:
    run = start_run(DOMAIN, 1001, "150.00", "USD")
    assert run is not None
    set_limit(shop.agent, Decimal(1000), admin)
    set_status(shop.agent, AgentStatus.PAUSED, admin)
    finish_run(run, "150.00", "USD")
    assert Run.objects.get().status == Status.STOPPED
    approval = Approval.objects.get()
    assert (approval.amount, approval.reason) == (Decimal("150.00"), AGENT_PAUSED)
    assert AuditEntry.objects.latest("pk").action == "run stopped"


def test_stopped_run_stays_final_after_the_agent_is_resumed(shop: Shop, admin: User) -> None:
    set_status(shop.agent, AgentStatus.PAUSED, admin)
    handle_order(DOMAIN, 1001, "150.00", "USD")
    set_status(shop.agent, AgentStatus.ACTIVE, admin)
    handle_order(DOMAIN, 1001, "150.00", "USD")
    assert Run.objects.get().status == Status.STOPPED
    assert Approval.objects.count() == 1


def test_nothing_is_decided_when_the_run_cannot_be_recorded(shop: Shop) -> None:
    run = start_run(DOMAIN, 1001, "150.00", "USD")
    assert run is not None
    with patch("audit.services.record", side_effect=RuntimeError), pytest.raises(RuntimeError):
        finish_run(run, "150.00", "USD")
    assert Run.objects.get().status == Status.RUNNING
    assert not Approval.objects.exists()
