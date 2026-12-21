from decimal import Decimal

import pytest

from limits.forms import LimitForm

LEVELS = [("agents.agent-1", "Agent: Order checker"), ("accounts.team-1", "Team: Support")]


def limit_form(amount: str, level: str = "agents.agent-1") -> LimitForm:
    return LimitForm({"level": level, "order_limit": amount}, levels=LEVELS)


def test_limit_form_has_a_level_and_an_amount_and_no_approval_or_notify_option() -> None:
    form = LimitForm(levels=LEVELS)
    assert list(form.fields) == ["level", "order_limit"]
    assert "checkbox" not in form.as_p()


@pytest.mark.parametrize("amount", ["300", "300.50", "0.01", "9999999999.99"])
def test_positive_amount_is_valid(amount: str) -> None:
    form = limit_form(amount)
    assert form.is_valid()
    assert form.cleaned_data["order_limit"] == Decimal(amount)


def test_empty_amount_is_valid_and_means_remove_the_limit() -> None:
    form = limit_form("")
    assert form.is_valid()
    assert form.cleaned_data["order_limit"] is None


@pytest.mark.parametrize(
    "amount",
    ["0", "-1", "1.005", "10000000000", "abc", "NaN"],
    ids=["zero", "negative", "three decimal places", "too large", "text", "not a number"],
)
def test_amount_that_is_not_a_positive_usd_amount_is_refused(amount: str) -> None:
    form = limit_form(amount)
    assert not form.is_valid()
    assert "order_limit" in form.errors


@pytest.mark.parametrize("level", ["", "accounts.team-2", "accounts.company-1"])
def test_level_that_is_not_offered_is_refused(level: str) -> None:
    form = limit_form("300", level)
    assert not form.is_valid()
    assert "level" in form.errors
