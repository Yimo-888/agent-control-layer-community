"""Exercise the server's detailed usage contract over HTTP with synthetic data."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import connection
from django.test import Client
from django.utils import timezone

from accounts.models import User
from agents.models import Agent, Status
from audit.models import AuditEntry
from runtime.models import ModelAlias, Run, UsageEvent
from runtime.schema import Policy
from runtime.services import configure
from tests.test_context_pricing import ASTRA, CLAUDE, load
from tests.test_pricing import USAGE, rate
from tests.test_runtime import META, call

DETAIL: dict[str, Any] = dict(
    kind="usage",
    key="u1",
    ms=35,
    request_model="mock",
    provider_request_id="req_1",
    uncached_input=200,
    cache_read=0,
    cache_write_tokens={},
    output=100,
)


def start(client: Client, agent: Agent, admin: User, tier: str = "standard") -> str:
    """Create a scoped run with room for long contexts."""
    configure(
        agent,
        admin,
        "policy",
        Policy(max_tokens=1_000_000),
        default_provider="test",
        service_tier=tier,
    )
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer " + configure(agent, admin, "rotate")
    url = f"/api/v1/runs/{uuid4()}/"
    call(client, url, "PUT", META)
    return url


@pytest.fixture
def path(client: Client, agent: Agent, admin: User) -> str:
    """Use standard tier unless the agent reports another tier."""
    return start(client, agent, admin)


def test_usage_bills_disjoint_buckets_once(client: Client, path: str, tmp_path: Path) -> None:
    assert "Imported 2" in load(tmp_path, {"astra": ASTRA, "haiku": CLAUDE})
    rate(provider="openai")
    ModelAlias.objects.create(provider="openai", alias="astra-dated", target="astra")
    report = DETAIL | dict(
        provider="openai",
        response_model="astra-dated",
        service_tier="default",
        uncached_input=260_000,
        cache_read=4000,
        cache_write_tokens={"30m": 3000, "12h": 5001},
        output=1000,
        inputs=272_001,
        outputs=1000,
        reported_cost_usd="99.123456789012",
    )
    reply = call(client, path, "POST", report)
    assert reply["pricing_status"] == "priced" and Decimal(reply["usd"]) == Decimal("4.48324")
    assert reply["remaining_tokens"] == 726_999
    event = UsageEvent.objects.get()
    assert event.model == event.response_model == "astra-dated"
    assert event.request_model == "mock" and event.price and event.price.model == "astra"
    assert (event.provider, event.provider_request_id, event.service_tier) == (
        "openai",
        "req_1",
        "standard",
    )
    assert (event.uncached_input, event.cache_read, event.output) == (260_000, 4000, 1000)
    assert event.cache_write_tokens == report["cache_write_tokens"]
    assert event.usage_source == "self_reported"
    assert event.unverified_cost_usd == Decimal(report["reported_cost_usd"])
    audit = AuditEntry.objects.get(action="usage").changes
    assert audit["usage_source"] == "self_reported"
    assert audit["reported_service_tier"] == "default" and audit["service_tier"] == "standard"
    assert Decimal(audit["unverified_cost_usd"]) == event.unverified_cost_usd
    assert Decimal(audit["usd"]) == event.usd == event.run.usd

    claude = DETAIL | dict(
        key="u2",
        provider="anthropic",
        request_model="haiku",
        uncached_input=97_000,
        cache_read=2000,
        cache_write_tokens={"5m": 800, "1h": 201, "unknown": 0},
        output=500,
    )
    reply = call(client, path, "POST", claude)
    assert UsageEvent.objects.get(key="u2").usd == Decimal("0.050551")
    assert reply["inputs"] == 372_002 and reply["outputs"] == 1500
    assert Decimal(reply["known_usd"]) == Decimal("4.533791")


def test_response_model_and_unverified_cost(client: Client, path: str) -> None:
    price = rate()
    first = call(client, path, "POST", DETAIL | {"model": "other"})
    assert Decimal(first["usd"]) == Decimal("0.0006")
    assert UsageEvent.objects.get().price == price
    report = DETAIL | dict(
        key="u2",
        provider_request_id="req_2",
        response_model="mock-unknown",
        reported_cost_usd=12,
    )
    result = call(client, path, "POST", report)
    assert result["usd"] is None and result["unpriced_count"] == 1
    assert Decimal(result["known_usd"]) == Decimal("0.0006")
    event = UsageEvent.objects.get(key="u2")
    assert event.unverified_cost_usd == 12 and event.price is None and event.usd is None
    assert event.model == "mock-unknown" and event.usage_source == "self_reported"
    audit = AuditEntry.objects.filter(action="usage").order_by("pk").last()
    assert audit and "usd" not in audit.changes


@pytest.mark.parametrize(
    "provider,setting,reported,expected",
    [
        ("openai", "unknown", "default", "priced"),
        ("anthropic", "unknown", "standard", "priced"),
        ("anthropic", "standard", "default", "unpriced"),
        ("openai", "standard", "priority", "unpriced"),
        ("test", "standard", "unknown", "unpriced"),
        ("test", "standard", None, "priced"),
        ("test", "unknown", None, "unpriced"),
    ],
)
def test_tier_precedence(
    client: Client,
    agent: Agent,
    admin: User,
    provider: str,
    setting: str,
    reported: str | None,
    expected: str,
) -> None:
    url = start(client, agent, admin, setting)
    price = rate(provider=provider)
    data = DETAIL | {"provider": provider}
    if reported:
        data["service_tier"] = reported
    assert call(client, url, "POST", data)["pricing_status"] == expected
    event = UsageEvent.objects.get()
    assert (event.usd is None) == (expected == "unpriced")
    assert event.price == price
    if expected == "unpriced":
        client.force_login(admin)
        assert b"standard tier, token cost only" not in client.get(f"/runs/{event.run_id}/").content


@pytest.mark.parametrize(
    "missing", ["uncached_input", "cache_read", "cache_write_tokens", "output"]
)
def test_incomplete_usage_is_counted_without_a_charge(
    client: Client,
    path: str,
    missing: str,
) -> None:
    price = rate(cache_write_prices={"5m": "1"})
    data = DETAIL | {"reported_cost_usd": "3.25"}
    del data[missing]
    reply = call(client, path, "POST", data)
    assert reply["pricing_status"] == "unpriced" and reply["calls"] == 1
    assert reply["usd"] is None and reply["known_usd"] is None and reply["unpriced_count"] == 1
    event = UsageEvent.objects.get()
    assert getattr(event, missing) is None and event.price == price and event.usd is None
    assert event.inputs == (0 if missing == "uncached_input" else 200)
    assert event.outputs == (0 if missing == "output" else 100)


def test_unknown_and_missing_rates_even_on_confirmed_free(
    client: Client, path: str, agent: Agent
) -> None:
    price = rate(input_price=0, output_price=0, cache_write_prices={"5m": "0"})
    price.confirmed_free_for.add(agent.company)
    for index, duration in enumerate(["unknown", "1h", "5m"]):
        report = DETAIL | dict(
            key=f"u{index}",
            provider_request_id=f"id{index}",
            cache_write_tokens={duration: 4},
        )
        result = call(client, path, "POST", report)
        assert result["inputs"] == 204 * (index + 1)
        event = UsageEvent.objects.get(key=report["key"])
        if duration == "5m":
            assert event.usd == 0 and result["pricing_status"] == "priced"
        else:
            assert event.usd is None and result["pricing_status"] == "unpriced"


def test_reject_invalid_or_sensitive_fields(client: Client, path: str) -> None:
    for invalid in (
        {"usage_source": "verified"},
        {"usd": "1"},
        {"reported_cost_usd": -1},
        {"prompt": "private"},
        {"response": "private"},
        {"api_key": "private"},
        {"provider_request_id": client.defaults["HTTP_AUTHORIZATION"].split()[1]},
        {"response_model": "sk-ant-example"},
        {"request_model": "sk-proj-example"},
        {"provider_request_id": "unstructured text"},
        {"request_model": None},
        {"cache_write_tokens": {"2h": 1}},
        {"cache_write_tokens": {"5m": -1}},
        {"cache_read": True},
        {"output": 1.5},
        {"uncached_input": 100_000_001},
        {"uncached_input": 100_000_000, "cache_read": 1},
        {"inputs": 201},
        {"outputs": 1},
        {"occurred_at": "2026-01-01T12:00:00"},
    ):
        assert call(client, path, "POST", DETAIL | invalid, 400) == {"error": "invalid_schema"}
    assert (
        not UsageEvent.objects.exists() and not AuditEntry.objects.filter(action="usage").exists()
    )


def test_time_bounds_replay_and_price_selection(client: Client, path: str) -> None:
    now = timezone.now()
    switch = now - timedelta(hours=1)
    old = rate(effective_from=now - timedelta(days=2), effective_to=switch, input_price=9)
    future = now + timedelta(seconds=301)
    current = rate(effective_from=switch, effective_to=future)
    rate(effective_from=future, input_price=15)
    for index, (seconds, adjusted, expected) in enumerate(
        [
            (-86401, True, current),
            (-86400, False, old),
            (-3600, False, current),
            (300, False, current),
            (301, True, current),
        ]
    ):
        when = now + timedelta(seconds=seconds)
        report = DETAIL | dict(
            key=f"u{index}",
            provider_request_id=f"req_{index}",
            occurred_at=when.isoformat(),
        )
        with patch("runtime.services.timezone.now", return_value=now):
            reply = call(client, path, "POST", report)
        assert reply.get("occurred_at_adjusted", False) is adjusted
        event = UsageEvent.objects.get(key=report["key"])
        assert event.occurred_at_adjusted is adjusted and event.occurred_at == (
            now if adjusted else when
        )
        assert event.price == expected
        audit = AuditEntry.objects.get(action="usage", changes__key=report["key"]).changes
        assert audit["occurred_at_adjusted"] is adjusted
        with patch("runtime.services.timezone.now", return_value=now + timedelta(days=2)):
            retry = call(client, path, "POST", report | {"key": f"retry{index}"})
        assert retry == reply | {"replayed": True}
        if adjusted:
            changed = report | {"occurred_at": (when + timedelta(seconds=1)).isoformat()}
            call(client, path, "POST", changed, 409)
    assert UsageEvent.objects.count() == Run.objects.get().calls == 5


def test_provider_request_id_scope_and_conflicts(
    client: Client,
    path: str,
    other_agent: Agent,
    other_admin: User,
) -> None:
    rate()
    report = DETAIL | {"reported_cost_usd": "99"}
    original = call(client, path, "POST", report)
    retry = report | {"key": "retry"}
    assert call(client, path, "POST", retry) == original | {"replayed": True}
    for change in (
        {"output": 99},
        {"ms": 36},
        {"response_model": "mock"},
        {"reported_cost_usd": 0},
        {"service_tier": "standard"},
        {"cache_write_tokens": {"5m": 1}},
    ):
        call(client, path, "POST", retry | change, 409)
    call(client, path, "POST", report | {"provider_request_id": "req_2"}, 409)
    second = f"/api/v1/runs/{uuid4()}/"
    call(client, second, "PUT", META)
    call(client, second, "POST", report, 409)
    assert call(client, second, "GET", {})["calls"] == 0
    assert call(client, path, "GET", {})["calls"] == 1
    assert AuditEntry.objects.filter(action="usage").count() == UsageEvent.objects.count() == 1
    call(client, path, "POST", {"kind": "finish", "key": "done", "code": "ok"})
    replay = call(client, path, "POST", retry)
    assert replay["replayed"] and replay["checkpoint"] == "done" and replay["calls"] == 1
    assert not call(client, second, "POST", report | {"provider": "other"})["replayed"]
    third = start(client, other_agent, other_admin)
    assert not call(client, third, "POST", report)["replayed"]
    assert UsageEvent.objects.count() == 3


def test_legacy_scope_without_id(client: Client, agent: Agent, admin: User) -> None:
    url = start(client, agent, admin, tier="unknown")
    rate()
    for key in ("u1", "u2"):
        result = call(client, url, "POST", USAGE | {"key": key})
        assert not result["replayed"] and result["pricing_status"] == "priced"
        assert call(client, url, "POST", USAGE | {"key": key})["replayed"]
    assert Run.objects.get().usd == Decimal("0.0012")
    assert UsageEvent.objects.filter(usage_source="self_reported", cache_read=None).count() == 2
    modern = USAGE | {"key": "u3", "request_model": "mock"}
    assert call(client, url, "POST", modern)["pricing_status"] == "unpriced"


@pytest.mark.parametrize(
    "extra",
    [
        {"request_model": "mock"},
        {"response_model": "mock"},
        {"provider_request_id": "req_1"},
        {"service_tier": "standard"},
        {"occurred_at": "2026-01-01T00:00:00Z"},
        {"reported_cost_usd": "0"},
        {"output": 100},
        {"uncached_input": 200},
        {"cache_read": 0},
        {"cache_write_tokens": {}},
    ],
)
def test_only_legacy_reports_get_flat_aggregate_pricing(
    client: Client,
    path: str,
    extra: dict[str, Any],
) -> None:
    price = rate()
    legacy = USAGE | {"provider": "test"}
    original = call(client, path, "POST", legacy)
    assert original["pricing_status"] == "priced" and Decimal(original["usd"]) == Decimal("0.0006")
    result = call(client, path, "POST", legacy | extra | {"key": "u2"})
    partial = UsageEvent.objects.get(key="u2")
    assert partial.price == price and partial.usd is None
    assert result["pricing_status"] == "unpriced" and result["known_usd"] == original["usd"]
    assert (result["inputs"], result["outputs"]) == (400, 200)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("case", ["retry", "changed", "other_agent"])
def test_parallel_provider_retries(agent: Agent, admin: User, case: str) -> None:
    rate()
    clients = [Client(), Client()]
    paths = [start(clients[0], agent, admin)]
    if case == "other_agent":
        other = Agent.objects.create(company=agent.company, name="second", status=Status.ACTIVE)
        paths.append(start(clients[1], other, admin))
    else:
        clients[1].defaults.update(clients[0].defaults)
        paths.append(paths[0])
    ready = Barrier(2, timeout=10)
    save = UsageEvent.save

    def racing_save(event: UsageEvent, **kwargs: Any) -> None:
        # Force both agents past the initial lookup before either can insert.
        if case == "other_agent":
            ready.wait()
        save(event, **kwargs)

    def submit(index: int) -> tuple[int, bool]:
        try:
            report = DETAIL | {"key": f"u{index}"}
            if case == "changed" and index:
                report["ms"] += 1
            ready.wait()
            result = clients[index].post(paths[index], report, content_type="application/json")
            return result.status_code, result.json().get("replayed", False)
        finally:
            connection.close()

    with patch.object(UsageEvent, "save", racing_save), ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(submit, range(2)))
    assert results == [(200, False), (200, True) if case == "retry" else (409, False)]
    assert AuditEntry.objects.filter(action="usage").count() == UsageEvent.objects.count() == 1
    assert sum(run.calls for run in Run.objects.all()) == 1
    assert sum(run.usd for run in Run.objects.all()) == Decimal("0.0006")
