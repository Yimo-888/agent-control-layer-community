"""Direct-provider pricing rules, independent of any live provider or catalog."""

import json
from decimal import Decimal
from io import StringIO
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone

from accounts.models import User
from agents.models import Agent
from audit.models import AuditEntry
from runtime.costs import calculate_request_cost
from runtime.models import ModelPrice, Run, UsageEvent
from runtime.pricing import price_for
from runtime.schema import Policy, Usage
from runtime.services import configure, exchange, history
from tests.test_pricing import PRICES, USAGE, rate

OPENAI = {
    "litellm_provider": "openai",
    "input_cost_per_token": 2.5e-6,
    "output_cost_per_token": 15e-6,
    "cache_read_input_token_cost": 0.25e-6,
    "input_cost_per_token_above_272k_tokens": 5e-6,
    "output_cost_per_token_above_272k_tokens": 22.5e-6,
    "cache_read_input_token_cost_above_272k_tokens": 0.5e-6,
    "input_cost_per_token_above_272k_tokens_priority": 10e-6,
    "openai_chat_model_config": {"input_cost_per_token_above_272k_tokens": 5e-6},
}
CLAUDE = {
    "litellm_provider": "anthropic",
    "input_cost_per_token": 0.1e-6,
    "output_cost_per_token": 0.5e-6,
    "cache_read_input_token_cost": 0.01e-6,
    "cache_creation_input_token_cost": 0.125e-6,
    "cache_creation_input_token_cost_above_1hr": 0.2e-6,
    "input_cost_per_token_above_100k_tokens": 0.5e-6,
    "output_cost_per_token_above_100k_tokens": 2.5e-6,
    "cache_read_input_token_cost_above_100k_tokens": 0.05e-6,
    "cache_creation_input_token_cost_above_100k_tokens": 0.625e-6,
    "cache_creation_input_token_cost_above_1hr_above_100k_tokens": 1e-6,
    "anthropic_chat_model_config": {"cache_creation_input_token_cost_above_1hr": 0.2e-6},
    "anthropic_provider_config": {"supports_compaction": True},
    "provider_specific_entry": {"us": 1.1, "fast": 2},
}
SPLIT = {k: v for k, v in CLAUDE.items() if "100k_tokens" not in k}
ROWS = {"tier": OPENAI, "both": CLAUDE, "split": SPLIT}


def load(tmp_path: Path, rows: dict[str, Any], *args: str) -> str:
    """Run the actual command and return its skip reasons."""
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(rows))
    report = StringIO()
    call_command("import_model_prices", str(path), *args, stdout=report)
    return report.getvalue()


@pytest.fixture
def cards(tmp_path: Path, db: None) -> dict[str, ModelPrice]:
    """Read the imported decimals back from PostgreSQL."""
    assert "Imported 3" in load(tmp_path, ROWS)
    return {p.model: p for p in ModelPrice.objects.all()}


# https://developers.openai.com/api/docs/pricing
@pytest.mark.parametrize(
    "read,expected", [(1999, "0.69049975"), (2000, "0.6905"), (2001, "1.3735005")]
)
def test_openai_counts_cached_input_and_reprices_entire_request(
    cards: dict[str, ModelPrice],
    read: int,
    expected: str,
) -> None:
    price = cards["tier"]
    assert price.context_threshold == 272_000
    assert price.ignored_fields == ["input_cost_per_token_above_272k_tokens_priority"]
    assert calculate_request_cost(
        price,
        uncached_input=270_000,
        cache_read=read,
        cache_write_tokens={},
        output=1000,
    ) == Decimal(expected)


# https://platform.claude.com/docs/en/about-claude/pricing#long-context-pricing
@pytest.mark.parametrize("hour,expected", [(199, "0.0101098"), (200, "0.01011"), (201, "0.050551")])
def test_haiku_counts_hits_and_both_writes_and_reprices_entire_request(
    cards: dict[str, ModelPrice],
    hour: int,
    expected: str,
) -> None:
    price = cards["both"]
    assert price.context_threshold == 100_000
    assert price.ignored_fields == ["provider_specific_entry.fast", "provider_specific_entry.us"]
    assert price.cache_write_price is None
    assert calculate_request_cost(
        price,
        uncached_input=97_000,
        cache_read=2000,
        cache_write_tokens={"5m": 800, "1h": hour},
        output=500,
    ) == Decimal(expected)


def test_no_inferred_durations_or_fallback_rates(cards: dict[str, ModelPrice]) -> None:
    price = cards["split"]
    assert price.context_threshold is None
    tokens: dict[str, Any] = dict(
        uncached_input=200_000,
        cache_read=0,
        cache_write_tokens={"5m": 100, "1h": 50},
        output=0,
    )
    assert calculate_request_cost(price, **tokens) == Decimal("0.0200225")
    price.cache_write_price = Decimal(10)
    for duration in ("unknown", "12h", "90m", "1hr", ""):
        assert (
            calculate_request_cost(
                price, **(tokens | {"cache_write_tokens": {"5m": 100, duration: 1}})
            )
            is None
        )
    del price.cache_write_prices["1h"]
    assert calculate_request_cost(price, **tokens) is None
    with pytest.raises(ValueError, match="Negative"):
        calculate_request_cost(price, **(tokens | {"cache_write_tokens": {"5m": -1}}))
    long = cards["both"]
    long.long_input_price = None
    assert calculate_request_cost(long, **tokens) is None


def test_old_reports_unpriced_for_all_new_dimensions_even_after_free_confirmation(
    cards: dict[str, ModelPrice],
    agent: Agent,
    admin: User,
) -> None:
    free = rate(
        model="free",
        provider="anthropic",
        input_price=0,
        output_price=0,
        cache_write_prices={"1h": "0"},
    )
    free.confirmed_free_for.add(agent.company)
    cards[free.model] = free
    configure(agent, admin, "policy", Policy(), service_tier="standard")
    token = configure(agent, admin, "rotate")
    run = Run.objects.create(company=agent.company, agent=agent, trace=uuid4(), context={})
    for model, price in cards.items():
        event = Usage.model_validate(
            USAGE | {"model": model, "key": model, "provider": price.provider}
        )
        assert exchange(token, run.trace, event)["pricing_status"] == "unpriced"
        usage = UsageEvent.objects.get(key=model)
        assert usage.usd is None and usage.price == price and usage.model == model
    run.refresh_from_db()
    assert run.calls == run.unpriced_count == history(run).count() == 4
    assert run.usd == 0 and run.inputs == 800 and run.outputs == 400


def test_version_only_changed_rates_and_keep_company_override(
    tmp_path: Path, cards: dict[str, ModelPrice], agent: Agent
) -> None:
    override = rate(agent.company, provider="anthropic", model="both")
    run = Run(company=agent.company)
    assert "Imported 0, unchanged 3" in load(tmp_path, ROWS)
    changed = {
        "tier": OPENAI | {"output_cost_per_token_above_272k_tokens": 24e-6},
        "both": CLAUDE | {"cache_creation_input_token_cost_above_1hr_above_100k_tokens": 2e-6},
        "split": SPLIT | {"cache_creation_input_token_cost": 1e-6},
    }
    assert "would import 3" in load(tmp_path, changed, "--dry-run")
    assert ModelPrice.objects.count() == 4
    assert "Imported 3" in load(tmp_path, changed)
    assert "Imported 0, unchanged 3" in load(tmp_path, changed)
    for old in cards.values():
        old.refresh_from_db()
        current = ModelPrice.objects.get(model=old.model, company=None, effective_to=None)
        assert current.effective_from == old.effective_to
    assert price_for(run, "anthropic", "both", timezone.now()) == override
    assert ModelPrice.objects.count() == 7


def test_single_write_is_never_relabelled_when_paired_prices_arrive(
    tmp_path: Path, agent: Agent, admin: User
) -> None:
    row = {
        "litellm_provider": "anthropic",
        "input_cost_per_token": 1.5e-6,
        "output_cost_per_token": 3e-6,
        "cache_creation_input_token_cost": 2e-6,
    }
    assert "Imported 1" in load(tmp_path, {"mock": row})
    old = ModelPrice.objects.get()
    assert old.cache_write_price == 2 and not old.needs_usage_details
    run = Run.objects.create(company=agent.company, agent=agent, trace=uuid4(), context={})
    token = configure(agent, admin, "rotate")
    data = USAGE | {"provider": "anthropic"}
    exchange(token, run.trace, Usage.model_validate(data))
    assert UsageEvent.objects.get().usd == Decimal("0.0006")
    row["cache_creation_input_token_cost_above_1hr"] = 4e-6
    assert "Imported 1" in load(tmp_path, {"mock": row})
    old.refresh_from_db()
    assert old.cache_write_price == 2 and old.cache_write_prices == {}
    new = ModelPrice.objects.get(effective_to=None)
    assert new.cache_write_price is None
    assert new.cache_write_prices == {"5m": "2", "1h": "4"}
    assert exchange(token, run.trace, Usage.model_validate(data))["replayed"]
    exchange(token, run.trace, Usage.model_validate(data | {"key": "u2"}))
    assert list(UsageEvent.objects.order_by("pk").values_list("price", "usd")) == [
        (old.pk, Decimal("0.0006")),
        (new.pk, None),
    ]


@pytest.mark.parametrize(
    "update,reason",
    [
        ({"unknown_price": 42}, "unknown_price"),
        ({"input_cost_per_token_above_200k_tokens": 0}, "above_200k_tokens"),
        ({"cache_creation_input_token_cost_above_12hr": 1e-6}, "above_12hr"),
        ({"provider_specific_entry": {"fast": 2, "future": 3}}, "future"),
        ({"anthropic_chat_model_config": {"unknown_rate": 1}}, "unknown_rate"),
        (
            {"anthropic_chat_model_config": {"cache_creation_input_token_cost_above_1hr": 0}},
            "conflicting",
        ),
        ({"cache_creation_input_token_cost": None}, "incomplete anthropic"),
        ({"output_cost_per_token_above_100k_tokens": None}, "incomplete context"),
        ({"cache_creation_input_token_cost_above_100k_tokens": -1}, "invalid rate"),
        ({"search_context_cost_per_query": {"future_rate": 0}}, "future_rate"),
        ({"metadata": {"search_context_cost_per_query": {"future_rate": 0}}}, "future_rate"),
        (
            {"metadata": {"input_cost_per_token_batches": {"new_rate": 0}}},
            "unsupported pricing structure",
        ),
    ],
)
def test_unknown_or_conflicting_dimensions_skip_whole_row(
    tmp_path: Path,
    cards: dict[str, ModelPrice],
    update: dict[str, Any],
    reason: str,
) -> None:
    output = load(tmp_path, {"both": CLAUDE | update})
    assert "Skipped 'both'" in output and reason in output
    assert ModelPrice.objects.get(model="both", effective_to=None) == cards["both"]


def test_override_form_validation_and_audit(client: Client, admin: User) -> None:
    client.force_login(admin)
    form = {
        "provider": "anthropic",
        "model": "example",
        "input_price": "1",
        "long_input_price": "2",
        "cache_write_5m_price": "1.25",
        "cache_write_1h_price": "2",
        "long_cache_write_1h_price": "4",
    }
    for invalid in ({"provider": "other"}, {"cache_write_price": "2"}, {"long_input_price": "-1"}):
        assert client.post(PRICES, form | invalid).status_code == 400
    assert client.post(PRICES, form).status_code == 302
    price = ModelPrice.objects.get()
    assert price.context_threshold == 100_000 and price.long_cache_write_prices == {"1h": "4"}
    audit = AuditEntry.objects.get(action="price added")
    assert audit.changes["context_threshold"]["to"] == 100_000
    assert audit.changes["cache_write_prices"]["to"] == {"5m": "1.25", "1h": "2"}
    page = client.get(PRICES).content
    assert b"&gt; 100000" in page and b"Unpriced for usage reports" in page


def test_database_rejects_invalid_context_and_negative_rates(db: None) -> None:
    for bad in (
        {"context_threshold": 272_000},
        {"long_input_price": 1},
        {"context_threshold": 100_000, "long_input_price": 2},
        {"context_threshold": 272_000, "long_output_price": -1},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            rate(None, provider="openai", **bad)
    price = rate(
        provider="openai",
        input_price=0,
        output_price=0,
        context_threshold=272_000,
        long_input_price=1,
    )
    assert not price.needs_free_confirmation
    with pytest.raises(IntegrityError, match="new price version"), transaction.atomic():
        ModelPrice.objects.filter(pk=price.pk).update(long_input_price=0)


# Standard GPT-6.3 Astra rates. Input includes both billed write lifetimes.
ASTRA = {
    "litellm_provider": "openai",
    "input_cost_per_token": 8e-6,
    "output_cost_per_token": 40e-6,
    "cache_read_input_token_cost": 0.4e-6,
    "cache_creation_input_token_cost": 10e-6,
    "cache_creation_input_token_cost_above_12hr": 20e-6,
    "input_cost_per_token_above_272k_tokens": 16e-6,
    "output_cost_per_token_above_272k_tokens": 60e-6,
    "cache_read_input_token_cost_above_272k_tokens": 0.8e-6,
    "cache_creation_input_token_cost_above_272k_tokens": 20e-6,
    "cache_creation_input_token_cost_above_12hr_above_272k_tokens": 40e-6,
    "openai_chat_model_config": {"cache_creation_input_token_cost_above_12hr": 20e-6},
    "background_completion_window_discount_multiplier_2h": 0.7,
}


@pytest.mark.parametrize("hours,expected", [(4999, "2.25158"), (5000, "2.2516"), (5001, "4.48324")])
def test_openai_mixed_writes_are_disjoint_and_select_tier(
    tmp_path: Path, db: None, hours: int, expected: str
) -> None:
    assert "Imported 1" in load(tmp_path, {"astra": ASTRA})
    price = ModelPrice.objects.get()
    assert price.cache_write_price is None and price.needs_usage_details
    assert price.cache_write_prices == {"30m": "10", "12h": "20"}
    assert price.long_cache_write_prices == {"30m": "20", "12h": "40"}
    assert price.ignored_fields == ["background_completion_window_discount_multiplier_2h"]
    assert calculate_request_cost(
        price,
        uncached_input=260_000,
        cache_read=4000,
        cache_write_tokens={"30m": 3000, "12h": hours},
        output=1000,
    ) == Decimal(expected)
    if hours > 5000:
        del price.long_cache_write_prices["12h"]
        assert (
            calculate_request_cost(
                price,
                uncached_input=260_000,
                cache_read=4000,
                cache_write_tokens={"30m": 3000, "12h": hours},
                output=1000,
            )
            is None
        )


def test_scheduled_optional_prices_are_checked_and_never_flattened(
    tmp_path: Path, db: None
) -> None:
    key = "input_cost_per_token_ultrafast"
    schedule = {
        "source": "https://developers.openai.com/api/docs/pricing",
        "effective_at": "2027-03-01T08:00:00Z",
        key: 48e-6,
    }
    row = ASTRA | {
        key: 24e-6,
        "scheduled_pricing": [schedule],
        "output_cost_per_token_decisions": 0,
    }
    assert "Imported 1" in load(tmp_path, {"model": row})
    price = ModelPrice.objects.get()
    assert price.input_price == 8 and price.output_price == 40
    assert {"scheduled_pricing", key, "output_cost_per_token_decisions"} <= set(
        price.ignored_fields
    )
    for invalid in (
        "future_fee",
        "input_cost_per_token",
        "cache_creation_input_token_cost_above_1hr",
    ):
        update = {"scheduled_pricing": [schedule | {invalid: 0}]}
        output = load(tmp_path, {"model": row | update})
        assert "Skipped 'model'" in output and invalid in output
    assert ModelPrice.objects.get().effective_to is None


def test_incomplete_or_unknown_openai_duration_is_skipped(tmp_path: Path, db: None) -> None:
    data = ASTRA.copy()
    del data["cache_creation_input_token_cost_above_12hr_above_272k_tokens"]
    assert "incomplete context rates: long_write.12h" in load(tmp_path, {"partial": data})
    for field in (
        "cache_creation_input_token_cost_above_24hr",
        "cache_creation_input_token_cost_above_1hr",
        "cache_creation_input_token_cost_above_12hr_future",
    ):
        output = load(tmp_path, {"model": ASTRA | {field: 0}})
        assert "Skipped 'model'" in output and field in output
    assert not ModelPrice.objects.exists()


def test_write_version_comparison_preserves_zero_and_never_uses_generic(
    tmp_path: Path, db: None
) -> None:
    row = ASTRA | {"cache_creation_input_token_cost": 0}
    assert "Imported 1" in load(tmp_path, {"model": row})
    first = ModelPrice.objects.get()
    assert first.cache_write_prices["30m"] == "0"
    assert "Imported 0, unchanged 1" in load(tmp_path, {"model": dict(reversed(row.items()))})
    row["cache_creation_input_token_cost_above_12hr_above_272k_tokens"] = 42e-6
    assert "Imported 1" in load(tmp_path, {"model": row})
    first.refresh_from_db()
    second = ModelPrice.objects.get(effective_to=None)
    assert first.effective_to == second.effective_from
    assert first.long_cache_write_prices["12h"] == "40"
    assert second.long_cache_write_prices["12h"] == "42"
    with pytest.raises(IntegrityError, match="new price version"), transaction.atomic():
        ModelPrice.objects.filter(pk=first.pk).update(cache_write_prices={"30m": "50"})


def test_unrecognized_duration_stays_unpriced_even_with_a_stored_rate(db: None) -> None:
    price = rate(input_price=0, output_price=0, cache_write_prices={"90m": "3"})
    assert not price.needs_free_confirmation and price.needs_usage_details
    assert (
        calculate_request_cost(
            price, uncached_input=0, cache_read=0, cache_write_tokens={"90m": 100}, output=0
        )
        is None
    )


@pytest.mark.parametrize(
    "prices",
    [
        {"5m": "-1"},
        {"30m": "0.0000001"},
        {"12h": "1000000"},
        {"1h": True},
        {"1h": "NaN"},
        {"5m": None},
        {"unknown": "1"},
        ["1"],
    ],
)
def test_database_rejects_invalid_write_prices(db: None, prices: object) -> None:
    with pytest.raises(IntegrityError, match="runtime_write_rates"), transaction.atomic():
        rate(cache_write_prices=prices)


def test_openai_admin_writes_are_visible_and_unpriced_for_aggregate_reports(
    client: Client, agent: Agent, admin: User
) -> None:
    client.force_login(admin)
    form = {
        "provider": "openai",
        "model": "example",
        "input_price": "1",
        "output_price": "2",
        "cache_write_30m_price": "1.25",
        "cache_write_12h_price": "2.50",
    }
    assert client.post(PRICES, form).status_code == 302
    price = ModelPrice.objects.get()
    assert (
        price.cache_write_prices == {"30m": "1.25", "12h": "2.5"}
        and price.context_threshold is None
    )
    page = client.get(PRICES).content.decode()
    assert "30m 1.25" in page and "12h 2.5" in page
    run = Run.objects.create(company=agent.company, agent=agent, trace=uuid4(), context={})
    event = Usage.model_validate(USAGE | {"model": "example", "provider": "openai"})
    result = exchange(configure(agent, admin, "rotate"), run.trace, event)
    assert result["pricing_status"] == "unpriced" and UsageEvent.objects.get().usd is None
