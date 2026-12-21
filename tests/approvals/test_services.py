from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied

from accounts.models import Company, Role, Team, User
from agents.models import Agent
from approvals.models import Approval, Status
from approvals.services import (
    AlreadyDecidedError,
    check_order,
    may_decide,
    may_open_inbox,
    resolve,
)
from audit.models import AuditEntry
from limits.services import Decision, limit_for, set_limit
from tests.approvals.conftest import make_approval
from tests.conftest import make_user

DECISIONS = [Status.APPROVED, Status.REJECTED]


def give_own_limit(approver: User, amount: str, admin: User) -> User:
    """Set the approver's own limit and return the approver as stored."""
    set_limit(approver, Decimal(amount), admin)
    return User.objects.get(pk=approver.pk)


def test_order_within_the_limit_needs_no_approval(agent: Agent, admin: User) -> None:
    set_limit(agent, Decimal(100), admin)
    assert check_order(agent, "1001", Decimal("100.00"), "USD") is None
    assert not Approval.objects.exists()


@pytest.mark.parametrize(
    ("limit", "currency", "reason"),
    [
        ("100", "USD", Decision.OVER_LIMIT),
        (None, "USD", Decision.NO_LIMIT),
        ("1000", "EUR", Decision.WRONG_CURRENCY),
    ],
)
def test_order_that_is_not_allowed_becomes_a_pending_approval_with_the_reason(
    agent: Agent, admin: User, limit: str | None, currency: str, reason: Decision
) -> None:
    set_limit(agent, Decimal(limit) if limit else None, admin)
    approval = check_order(agent, "1001", Decimal("150.00"), currency)
    assert approval == Approval.objects.get()
    assert (approval.company, approval.agent, approval.status) == (
        agent.company,
        agent,
        Status.PENDING,
    )
    assert (approval.order_ref, approval.amount, approval.currency, approval.reason) == (
        "1001",
        Decimal("150.00"),
        currency,
        reason,
    )
    entry = AuditEntry.objects.latest("pk")
    assert (entry.company, entry.actor, entry.action) == (agent.company, None, "approval requested")
    assert (entry.target_type, entry.target_id) == ("approvals.approval", approval.pk)
    assert entry.changes["reason"] == {"from": None, "to": reason}
    assert entry.changes["amount"] == {"from": None, "to": "150.00"}


@pytest.mark.parametrize("amount", [Decimal(-1), Decimal("NaN"), "abc", "", "1.005"])
def test_order_with_an_unreadable_amount_becomes_an_approval_without_an_amount(
    agent: Agent, admin: User, amount: Decimal | str
) -> None:
    set_limit(agent, Decimal(1000), admin)
    approval = check_order(agent, "1001", amount, "USD")
    assert approval == Approval.objects.get()
    assert (approval.amount, approval.reason) == (None, Decision.INVALID_AMOUNT)
    assert AuditEntry.objects.latest("pk").changes["amount"] == {"from": None, "to": None}


def test_amount_sent_as_text_is_read_as_a_number(agent: Agent, admin: User) -> None:
    set_limit(agent, Decimal(100), admin)
    assert check_order(agent, "1001", "100.00", "USD") is None
    approval = check_order(agent, "1002", "100.01", "USD")
    assert approval is not None
    assert (approval.amount, approval.reason) == (Decimal("100.01"), Decision.OVER_LIMIT)


def test_approval_is_not_created_when_the_audit_entry_cannot_be_written(agent: Agent) -> None:
    with patch("approvals.services.record", side_effect=RuntimeError), pytest.raises(RuntimeError):
        check_order(agent, "1001", Decimal(1), "USD")
    assert not Approval.objects.exists()


@pytest.mark.parametrize(
    ("role", "allowed"), [(Role.ADMIN, True), (Role.APPROVER, True), (Role.VIEWER, False)]
)
def test_admins_and_approvers_may_open_the_inbox(
    company: Company, role: Role, allowed: bool
) -> None:
    assert may_open_inbox(make_user(company, role)) is allowed


def test_logged_out_user_may_not_open_the_inbox() -> None:
    assert not may_open_inbox(AnonymousUser())


@pytest.mark.parametrize("amount", ["0.01", "150.00", "9999999999.99"])
def test_admin_may_approve_any_amount_without_a_limit_of_their_own(
    agent: Agent, admin: User, amount: str
) -> None:
    assert admin.order_limit is None
    assert may_decide(admin, make_approval(agent, amount), Status.APPROVED)


@pytest.mark.parametrize(
    ("own_limit", "allowed"),
    [("200.00", True), ("150.00", True), ("149.99", False)],
    ids=["above the order", "exactly the order", "one cent short"],
)
def test_approver_may_approve_only_within_their_own_limit(
    approval: Approval, approver: User, admin: User, own_limit: str, allowed: bool
) -> None:
    approver = give_own_limit(approver, own_limit, admin)
    assert may_decide(approver, approval, Status.APPROVED) is allowed


def test_only_an_admin_may_approve_an_order_with_an_unreadable_amount(
    agent: Agent, approver: User, admin: User
) -> None:
    approval = make_approval(agent, None)
    approver = give_own_limit(approver, "1000", admin)
    assert not may_decide(approver, approval, Status.APPROVED)
    assert may_decide(approver, approval, Status.REJECTED)
    assert may_decide(admin, approval, Status.APPROVED)


def test_approver_with_no_limit_of_their_own_cannot_approve(
    approval: Approval, approver: User
) -> None:
    assert approver.order_limit is None
    assert not may_decide(approver, approval, Status.APPROVED)


@pytest.mark.parametrize("level", ["agent", "team", "company"])
def test_agent_team_and_company_limits_give_an_approver_no_authority(
    agent: Agent, team: Team, approver: User, admin: User, level: str
) -> None:
    agent.team = team
    agent.save()
    make_approval(agent)
    holders: dict[str, Company | Team | Agent] = {
        "agent": agent,
        "team": team,
        "company": agent.company,
    }
    set_limit(holders[level], Decimal(1000), admin)
    approval = Approval.objects.select_related("agent__team", "agent__company").get()
    assert limit_for(approval.agent)[0] == Decimal(1000)  # the lookup covers the order
    assert not may_decide(approver, approval, Status.APPROVED)
    with pytest.raises(PermissionDenied):
        resolve(approval, Status.APPROVED, approver)
    assert Approval.objects.get().status == Status.PENDING


def test_approvers_own_limit_counts_even_when_the_agent_limit_is_lower(
    agent: Agent, approval: Approval, approver: User, admin: User
) -> None:
    set_limit(agent, Decimal(100), admin)
    approver = give_own_limit(approver, "200", admin)
    assert may_decide(approver, approval, Status.APPROVED)


def test_approver_cannot_approve_an_order_in_another_currency(
    agent: Agent, approver: User, admin: User
) -> None:
    approver = give_own_limit(approver, "1000", admin)
    approval = make_approval(agent, "150.00", "EUR")
    assert not may_decide(approver, approval, Status.APPROVED)
    assert may_decide(admin, approval, Status.APPROVED)


def test_approver_may_reject_without_a_limit_of_their_own(
    approval: Approval, approver: User
) -> None:
    assert may_decide(approver, approval, Status.REJECTED)


@pytest.mark.parametrize("status", DECISIONS)
def test_viewer_and_logged_out_user_may_not_decide(approval: Approval, status: Status) -> None:
    assert not may_decide(make_user(approval.company, Role.VIEWER), approval, status)
    assert not may_decide(AnonymousUser(), approval, status)


@pytest.mark.parametrize("status", DECISIONS)
def test_admin_of_another_company_may_not_decide(
    approval: Approval, other_admin: User, status: Status
) -> None:
    assert not may_decide(other_admin, approval, status)
    with pytest.raises(PermissionDenied):
        resolve(approval, status, other_admin)
    assert Approval.objects.get().status == Status.PENDING
    assert not AuditEntry.objects.exists()


@pytest.mark.parametrize("status", DECISIONS)
def test_decision_is_stored_and_recorded(approval: Approval, admin: User, status: Status) -> None:
    resolve(approval, status, admin)
    assert Approval.objects.get().status == status
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (approval.company, admin, status)
    assert (entry.target_type, entry.target_id) == ("approvals.approval", approval.pk)
    assert entry.changes == {"status": {"from": "pending", "to": status}}


def test_approver_within_their_own_limit_approves_and_it_is_recorded(
    approval: Approval, approver: User, admin: User
) -> None:
    approver = give_own_limit(approver, "200", admin)
    resolve(approval, Status.APPROVED, approver)
    assert Approval.objects.get().status == Status.APPROVED
    assert AuditEntry.objects.latest("pk").actor == approver


def test_refused_decision_changes_and_records_nothing(approval: Approval, approver: User) -> None:
    with pytest.raises(PermissionDenied):
        resolve(approval, Status.APPROVED, approver)
    assert Approval.objects.get().status == Status.PENDING
    assert not AuditEntry.objects.exists()


@pytest.mark.parametrize("first", DECISIONS)
@pytest.mark.parametrize("second", DECISIONS)
def test_second_decision_is_refused(
    approval: Approval, admin: User, first: Status, second: Status
) -> None:
    resolve(approval, first, admin)
    with pytest.raises(AlreadyDecidedError, match=f"already {first}"):
        resolve(approval, second, admin)
    assert Approval.objects.get().status == first
    assert AuditEntry.objects.count() == 1


def test_decision_is_undone_when_the_audit_entry_cannot_be_written(
    approval: Approval, admin: User
) -> None:
    with patch("audit.services.record", side_effect=RuntimeError), pytest.raises(RuntimeError):
        resolve(approval, Status.APPROVED, admin)
    assert Approval.objects.get().status == Status.PENDING
