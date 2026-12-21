from decimal import Decimal
from itertools import combinations
from unittest.mock import patch

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from pytest_django import DjangoAssertNumQueries

from accounts.models import Company, Role, Team, User
from agents.models import Agent
from audit.models import AuditEntry
from limits.services import Decision, decide, limit_for, set_limit
from tests.conftest import make_user

Holder = Company | Team | Agent | User
LEVELS = ("agent", "team", "company")  # most specific first
HOLDERS = ("person", *LEVELS)  # a person holds a limit too, but it is not a lookup level
AMOUNTS = dict(zip(HOLDERS, map(Decimal, ("10.00", "20.00", "30.00", "40.00")), strict=True))
EVERY_COMBINATION = [levels for size in range(4) for levels in combinations(LEVELS, size)]


@pytest.fixture
def agent(agent: Agent, team: Team) -> Agent:
    """Put the shared agent in a team, so all three levels exist."""
    agent.team = team
    agent.save()
    return agent


@pytest.fixture
def holders(agent: Agent, team: Team, approver: User) -> dict[str, Holder]:
    """Return each object that can hold a limit, by name."""
    return {"person": approver, "agent": agent, "team": team, "company": agent.company}


def set_limits(levels: tuple[str, ...], holders: dict[str, Holder], admin: User) -> None:
    """Give each named level its own amount from AMOUNTS."""
    for level in levels:
        set_limit(holders[level], AMOUNTS[level], admin)


def stored(agent: Agent) -> Agent:
    return Agent.objects.select_related("team", "company").get(pk=agent.pk)


@pytest.mark.parametrize("levels", EVERY_COMBINATION, ids=lambda levels: "+".join(levels) or "none")
def test_the_most_specific_level_that_is_set_wins(
    agent: Agent, admin: User, holders: dict[str, Holder], levels: tuple[str, ...]
) -> None:
    set_limits(levels, holders, admin)
    expected = (AMOUNTS[levels[0]], holders[levels[0]]) if levels else (None, None)
    assert limit_for(stored(agent)) == expected


@pytest.mark.parametrize("level", LEVELS)
def test_a_limit_at_each_level_allows_orders_up_to_it(
    agent: Agent, admin: User, holders: dict[str, Holder], level: str
) -> None:
    set_limits((level,), holders, admin)
    assert decide(agent, AMOUNTS[level], "USD") == Decision.ALLOW
    assert decide(agent, AMOUNTS[level] + Decimal("0.01"), "USD") == Decision.OVER_LIMIT


@pytest.mark.parametrize("levels", EVERY_COMBINATION, ids=lambda levels: "+".join(levels) or "none")
def test_a_persons_limit_is_never_part_of_the_lookup(
    agent: Agent, admin: User, holders: dict[str, Holder], levels: tuple[str, ...]
) -> None:
    set_limits(("person", *levels), holders, admin)
    expected = (AMOUNTS[levels[0]], holders[levels[0]]) if levels else (None, None)
    assert limit_for(stored(agent)) == expected


def test_agent_without_a_team_uses_the_company_limit(
    agent: Agent, admin: User, holders: dict[str, Holder]
) -> None:
    set_limits(("team", "company"), holders, admin)
    agent.team = None
    agent.save()
    assert limit_for(stored(agent)) == (AMOUNTS["company"], agent.company)


def test_order_with_no_limit_at_all_goes_to_approval(agent: Agent) -> None:
    assert decide(agent, Decimal("0.01"), "USD") == Decision.NO_LIMIT


def test_another_companys_limits_are_not_used(
    agent: Agent, other_agent: Agent, other_admin: User
) -> None:
    set_limit(other_agent, Decimal(500), other_admin)
    set_limit(other_agent.company, Decimal(500), other_admin)
    assert decide(agent, Decimal(1), "USD") == Decision.NO_LIMIT


@pytest.mark.parametrize(
    ("amount", "decision"),
    [
        ("99.99", Decision.ALLOW),
        ("100.00", Decision.ALLOW),
        ("100.01", Decision.OVER_LIMIT),
        ("0", Decision.ALLOW),
        ("-1", Decision.INVALID_AMOUNT),
        ("NaN", Decision.INVALID_AMOUNT),
        ("Infinity", Decision.INVALID_AMOUNT),
    ],
    ids=["below", "exactly at", "one cent over", "zero", "negative", "not a number", "infinite"],
)
def test_order_is_compared_with_the_limit(
    agent: Agent, admin: User, amount: str, decision: Decision
) -> None:
    set_limit(agent, Decimal("100.00"), admin)
    assert decide(agent, Decimal(amount), "USD") == decision


def test_amount_that_could_not_be_read_goes_to_approval(agent: Agent, admin: User) -> None:
    set_limit(agent, Decimal(100), admin)
    assert decide(agent, None, "USD") == Decision.INVALID_AMOUNT


def test_stored_zero_limit_still_sends_every_paid_order_to_approval(agent: Agent) -> None:
    agent.order_limit = Decimal(0)  # set_limit refuses zero; a row saved before that may hold it
    agent.save()
    assert decide(agent, Decimal("0.01"), "USD") == Decision.OVER_LIMIT
    assert decide(agent, Decimal(0), "USD") == Decision.ALLOW


def test_order_in_another_currency_goes_to_approval(agent: Agent, admin: User) -> None:
    set_limit(agent, Decimal(100), admin)
    assert decide(agent, Decimal(1), "EUR") == Decision.WRONG_CURRENCY


def test_changed_limit_counts_right_away_and_takes_one_query(
    agent: Agent, admin: User, django_assert_num_queries: DjangoAssertNumQueries
) -> None:
    set_limit(agent.company, Decimal(100), admin)
    loaded_before_the_change = stored(agent)
    set_limit(agent.company, Decimal(50), admin)
    with django_assert_num_queries(1):
        assert decide(loaded_before_the_change, Decimal(60), "USD") == Decision.OVER_LIMIT


@pytest.mark.parametrize("level", HOLDERS)
def test_setting_a_limit_on_each_holder_is_stored_and_recorded(
    agent: Agent, admin: User, holders: dict[str, Holder], level: str
) -> None:
    holder = holders[level]
    set_limit(holder, Decimal("250.00"), admin)
    holder.refresh_from_db()
    assert holder.order_limit == Decimal("250.00")
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (agent.company, admin, "limit changed")
    assert (entry.target_type, entry.target_id) == (holder._meta.label_lower, holder.pk)
    assert entry.changes == {"order_limit": {"from": None, "to": "250.00"}}


def test_limit_is_recorded_with_two_decimal_places_however_it_is_given(
    agent: Agent, admin: User
) -> None:
    set_limit(agent, Decimal(250), admin)
    assert AuditEntry.objects.get().changes == {"order_limit": {"from": None, "to": "250.00"}}


def test_removing_a_limit_is_stored_and_recorded(agent: Agent, admin: User) -> None:
    set_limit(agent, Decimal("250.00"), admin)
    set_limit(agent, None, admin)
    assert Agent.objects.get().order_limit is None
    assert AuditEntry.objects.latest("pk").changes == {
        "order_limit": {"from": "250.00", "to": None}
    }


def test_setting_the_same_limit_again_records_nothing(agent: Agent, admin: User) -> None:
    set_limit(agent, Decimal("250.00"), admin)
    set_limit(agent, Decimal(250), admin)
    assert AuditEntry.objects.count() == 1


@pytest.mark.parametrize("role", [Role.APPROVER, Role.VIEWER])
def test_only_an_admin_can_change_a_limit(agent: Agent, role: Role) -> None:
    with pytest.raises(PermissionDenied):
        set_limit(agent, Decimal(100), make_user(agent.company, role))
    assert Agent.objects.get().order_limit is None
    assert not AuditEntry.objects.exists()


@pytest.mark.parametrize("level", ["agent", "company"])
def test_admin_of_another_company_cannot_change_a_limit(
    agent: Agent, other_admin: User, level: str
) -> None:
    with pytest.raises(PermissionDenied):
        set_limit(agent if level == "agent" else agent.company, Decimal(100), other_admin)
    assert stored(agent).order_limit is None
    assert stored(agent).company.order_limit is None
    assert not AuditEntry.objects.exists()


def test_logged_out_user_cannot_change_a_limit(agent: Agent) -> None:
    with pytest.raises(PermissionDenied):
        set_limit(agent, Decimal(100), AnonymousUser())


def test_user_without_a_company_cannot_get_a_limit(db: None) -> None:
    staff = make_user(None, Role.ADMIN)
    with pytest.raises(PermissionDenied):
        set_limit(staff, Decimal(100), staff)


@pytest.mark.parametrize(
    "amount",
    ["0", "0.00", "-0.01", "NaN", "1.005", "10000000000"],
    ids=["zero", "zero with places", "negative", "not a number", "3 places", "too large"],
)
def test_invalid_amount_is_refused(agent: Agent, admin: User, amount: str) -> None:
    with pytest.raises(ValidationError):
        set_limit(agent, Decimal(amount), admin)
    assert Agent.objects.get().order_limit is None
    assert not AuditEntry.objects.exists()


def test_text_that_is_not_an_amount_is_refused(agent: Agent, admin: User) -> None:
    with pytest.raises(ValidationError):
        set_limit(agent, "abc", admin)  # type: ignore[arg-type]
    assert Agent.objects.get().order_limit is None


def test_limit_is_undone_when_the_audit_entry_cannot_be_written(agent: Agent, admin: User) -> None:
    with patch("audit.services.record", side_effect=RuntimeError), pytest.raises(RuntimeError):
        set_limit(agent, Decimal(100), admin)
    assert Agent.objects.get().order_limit is None
