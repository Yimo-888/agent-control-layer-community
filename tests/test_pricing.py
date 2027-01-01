"""Central pricing, event snapshots, and the service's existing retry boundary."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from threading import Barrier
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.conf import settings as django_settings
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client
from django.utils import timezone

from accounts.models import Company, User
from agents.models import Agent
from audit.models import AuditEntry
from runtime.costs import calculate_cost
from runtime.models import Connection, ModelPrice, Run, UsageEvent
from runtime.pricing import add_price, price_for
from runtime.schema import Policy, Usage
from runtime.services import configure, exchange, history
from tests.test_runtime import META, call

PRICES = "/model-prices/"
USAGE = dict(kind="usage", key="u1", model="mock", inputs=200, outputs=100, ms=35)


@pytest.fixture
def path(client: Client, admin: User, agent: Agent) -> str:
    """Start a legacy trace with no default provider."""
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer " + configure(agent, admin, "rotate")
    url = f"/api/v1/runs/{uuid4()}/"
    call(client, url, "PUT", META)
    return url


def rate(company: Company | None = None, **kwargs: Any) -> ModelPrice:
    """Use synthetic rates only."""
    fields = dict(
        company=company,
        provider="test",
        model="mock",
        input_price=Decimal("1.5"),
        output_price=Decimal(3),
        source="admin" if company else "import",
    )
    return ModelPrice.objects.create(**(fields | kwargs))


def test_decimal_cost_cached_and_missing_rates() -> None:
    assert calculate_cost(
        uncached_input=100,
        cache_read=40,
        cache_write=10,
        output=50,
        input_price=Decimal("1.5"),
        cache_read_price=Decimal("0.25"),
        cache_write_price=Decimal(2),
        output_price=Decimal(3),
    ) == Decimal("0.00033")
    assert (
        calculate_cost(uncached_input=0, output=1, input_price=None, output_price=Decimal(0)) == 0
    )
    assert (
        calculate_cost(
            uncached_input=0, cache_write=1, output=0, input_price=None, output_price=None
        )
        is None
    )


def test_provider_selection_is_explicit(
    client: Client, path: str, admin: User, agent: Agent
) -> None:
    shared = rate()
    assert call(client, path, "POST", USAGE)["pricing_status"] == "unpriced"
    legacy = rate(agent.company, provider="@legacy", source="legacy")
    call(client, path, "POST", USAGE | {"key": "u2"})
    assert UsageEvent.objects.get(key="u2").price == legacy
    client.force_login(admin)
    settings = f"/agents/{agent.pk}/connection/"
    form = {"action": "policy", "policy": "{}", "default_provider": "test"}
    assert client.post(settings, form).status_code == 302
    assert Connection.objects.get().default_provider == "test"
    assert b'value="test"' in client.get(settings).content
    call(client, path, "POST", USAGE | {"key": "u3"})
    assert UsageEvent.objects.get(key="u3").price == shared
    call(client, path, "POST", USAGE | {"key": "u4", "provider": "other"})
    assert UsageEvent.objects.get(key="u4").price is None
    assert client.post(settings, form | {"default_provider": "@legacy"}).status_code == 400
    assert (
        client.post(settings, form | {"policy": '{"prices":{"mock":["0","0"]}}'}).status_code == 400
    )
    call(client, path, "POST", USAGE | {"key": "bad", "provider": "@legacy"}, 400)
    assert client.post(settings, form | {"default_provider": "missing"}).status_code == 302
    call(client, path, "POST", USAGE | {"key": "u5"})
    assert UsageEvent.objects.get(key="u5").price is None


def test_partial_run_totals_and_warning(client: Client, path: str, admin: User) -> None:
    rate()
    rate(model="partial", output_price=None)
    first = call(client, path, "POST", USAGE)
    assert first["known_usd"] is None and first["usd"] is None
    assert UsageEvent.objects.get().usd is None
    call(client, path, "POST", USAGE | {"provider": "test", "key": "u2"})
    result = call(
        client, path, "POST", USAGE | {"provider": "test", "key": "u3", "model": "partial"}
    )
    assert result["unpriced_count"] == 2 and result["pricing_status"] == "unpriced"
    assert result["usd"] is None and Decimal(result["known_usd"]) == Decimal("0.0006")
    partial = UsageEvent.objects.get(key="u3")
    assert partial.usd is None and partial.price is not None
    run = Run.objects.get()
    assert run.calls == 3 and history(run).latest("pk").changes["pricing_status"] == "unpriced"
    client.force_login(admin)
    for url in ("/runs/", f"/runs/{run.pk}/"):
        page = client.get(url).content.decode()
        assert "Known subtotal: $0.0006" in page and "Unpriced calls: 2" in page
        assert "Est. $" not in page
    client.cookies[django_settings.LANGUAGE_COOKIE_NAME] = "zh-hans"
    assert "已计价小计" in client.get(f"/runs/{run.pk}/").content.decode()


@pytest.mark.parametrize("shared", [True, False])
def test_database_excludes_overlaps_including_null_scope(company: Company, shared: bool) -> None:
    start = timezone.now()
    end = start + timedelta(days=1)
    scope = None if shared else company
    rate(scope, effective_from=start, effective_to=end)
    rate(scope, effective_from=end)
    with pytest.raises(IntegrityError, match="runtime_price_no_overlap"), transaction.atomic():
        rate(scope, effective_from=start - timedelta(days=1), effective_to=end)
    with pytest.raises(IntegrityError, match="runtime_price_no_overlap"), transaction.atomic():
        rate(scope, effective_from=end + timedelta(days=2))
    with pytest.raises(IntegrityError), transaction.atomic():
        rate(scope, provider="bad", input_price=Decimal(-1))


def test_override_changes_future_charges_only(
    client: Client, path: str, admin: User, agent: Agent, other_company: Company
) -> None:
    shared = rate()
    rate(other_company, input_price=Decimal(50))
    run = Run.objects.get()
    first = rate(agent.company)
    data = USAGE | {"provider": "test"}
    call(client, path, "POST", data)
    start = timezone.now()
    end = start + timedelta(days=1)
    replacement = ModelPrice(
        provider="test",
        model="mock",
        effective_from=start,
        effective_to=end,
        input_price=Decimal(5),
        output_price=Decimal(3),
    )
    add_price(agent.company, admin, replacement)
    assert price_for(run, "test", "mock", start - timedelta(microseconds=1)) == first
    assert price_for(run, "test", "mock", start) == replacement
    assert price_for(run, "test", "mock", end) == shared
    assert call(client, path, "POST", data)["replayed"]
    call(client, path, "POST", data | {"key": "u2"})
    assert list(UsageEvent.objects.order_by("pk").values_list("price", "usd")) == [
        (first.pk, Decimal("0.0006")),
        (replacement.pk, Decimal("0.0013")),
    ]
    assert history(run).filter(action="usage").count() == 2
    with pytest.raises(ProtectedError):
        first.delete()
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        UsageEvent.objects.filter(price=first).update(usd=0)
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        UsageEvent.objects.filter(price=first).delete()
    with pytest.raises(IntegrityError, match="new price version"), transaction.atomic():
        ModelPrice.objects.filter(pk=first.pk).update(input_price=Decimal(40))
    with pytest.raises(IntegrityError, match="new price version"), transaction.atomic():
        first.output_price = Decimal(40)
        first.save()


def test_audit_failure_rolls_back_usage(client: Client, path: str) -> None:
    rate()
    data = USAGE | {"provider": "test"}
    with patch("runtime.services.record", side_effect=RuntimeError), pytest.raises(RuntimeError):
        call(client, path, "POST", data)
    run = Run.objects.get()
    assert not UsageEvent.objects.exists() and not history(run).filter(action="usage").exists()
    assert (run.calls, run.usd, run.inputs, run.outputs, run.checkpoint) == (
        0,
        Decimal(0),
        0,
        0,
        "",
    )
    call(client, path, "POST", data)
    call(client, path, "POST", data | {"inputs": 42}, 409)
    assert UsageEvent.objects.count() == 1 and history(run).filter(action="usage").count() == 1


@pytest.mark.django_db(transaction=True)
def test_parallel_retries_record_one_charge(agent: Agent, admin: User) -> None:
    rate()
    configure(agent, admin, "policy", Policy(), default_provider="test")
    secret = configure(agent, admin, "rotate")
    run = Run.objects.create(trace=uuid4(), agent=agent, company=agent.company, context=META)
    event = Usage.model_validate(USAGE)
    ready = Barrier(2, timeout=10)

    def submit(_: int) -> bool:
        try:
            ready.wait()
            return bool(exchange(secret, run.trace, event)["replayed"])
        finally:
            connection.close()

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(submit, range(2))) == 1
    run.refresh_from_db()
    assert run.usd == Decimal("0.0006") and run.calls == 1
    assert UsageEvent.objects.count() == 1 and history(run).filter(action="usage").count() == 1


def test_admin_prices_are_company_scoped(
    client: Client, admin: User, other_admin: User, approver: User, company: Company
) -> None:
    rate(model="shared-model")
    form = {
        "provider": "test",
        "model": "private-model",
        "input_price": "0",
        "output_price": "2",
        "effective_from": "2026-01-01T00:00",
    }
    client.force_login(approver)
    assert client.get(PRICES).status_code == client.post(PRICES, form).status_code == 403
    with pytest.raises(PermissionDenied):
        add_price(company, other_admin, ModelPrice())
    client.force_login(admin)
    assert client.post(PRICES, form | {"input_price": "-1"}).status_code == 400
    assert client.post(PRICES, form | {"effective_to": "2025-12-30T00:00"}).status_code == 400
    assert client.post(PRICES, form).status_code == 302
    assert client.post(PRICES, form).status_code == 409
    assert client.post(PRICES, form | {"effective_from": "2026-02-01T00:00"}).status_code == 302
    assert (
        AuditEntry.objects.filter(action="price added", actor=admin, company=company).count() == 2
    )
    assert b"private-model" in client.get(PRICES, {"q": "private"}).content
    client.force_login(other_admin)
    page = client.get(PRICES).content
    assert b"shared-model" in page and b"private-model" not in page


def test_litellm_dry_run_unsupported_and_overrides(tmp_path: Path, company: Company) -> None:
    path = tmp_path / "model_prices_and_context_window.json"
    company_rate = rate(company, input_price=Decimal(80))
    path.write_text("""{
      "mock": {"litellm_provider":"test", "input_cost_per_token":1e-6,
               "output_cost_per_token":3e-6, "cache_read_input_token_cost":2.5e-7,
               "cache_creation_input_token_cost":0},
      "long": {"litellm_provider":"test", "input_cost_per_token":1e-6,
               "input_cost_per_token_flex":5e-7,
               "input_cost_per_token_above_200k_tokens":7e-6},
      "duration": {"litellm_provider":"test", "cache_creation_input_token_cost":1e-6,
                   "regional_endpoint_uplift_multiplier":1.1,
                   "cache_creation_input_token_cost_above_1hr":5e-6},
      "tier": {"litellm_provider":"test", "input_cost_per_token":1e-6, "tiered_pricing":[{}]},
      "unknown": {"litellm_provider":"test", "input_cost_per_token":1e-6,
                  "input_cost_per_token_priority":2e-6, "new_dimension":2},
      "nested": {"litellm_provider":"test", "input_cost_per_token":1e-6,
                 "openai_provider_config":{"input_cost_per_token_above_272k_tokens":2e-6}},
      "precision": {"litellm_provider":"test", "input_cost_per_token":1e-14},
      "negative": {"litellm_provider":"test", "input_cost_per_token":-1},
      "empty": {"litellm_provider":"test"}
    }""")

    def load(*args: str) -> str:
        report = StringIO()
        call_command("import_model_prices", str(path), *args, stdout=report)
        return report.getvalue()

    report = load("--dry-run")
    assert "would import 1" in report and ModelPrice.objects.count() == 1
    for name in ("long", "duration", "tier", "unknown", "nested", "precision", "negative", "empty"):
        assert f"Skipped '{name}'" in report
    assert "Imported 1" in load()
    first = ModelPrice.objects.get(company=None)
    assert (
        first.input_price,
        first.output_price,
        first.cache_read_price,
        first.cache_write_price,
    ) == (Decimal(1), Decimal(3), Decimal("0.25"), Decimal(0))
    assert "unchanged 1" in load()
    path.write_text(path.read_text().replace("1e-6", "4e-6"))
    assert "would import 1" in load("--dry-run")
    first.refresh_from_db()
    assert first.effective_to is None
    assert "Imported 1" in load()
    first.refresh_from_db()
    company_rate.refresh_from_db()
    assert company_rate.input_price == Decimal(80) and company_rate.effective_to is None
    assert first.effective_to == ModelPrice.objects.get(company=None, input_price=4).effective_from


def test_standard_prices_and_legacy_agent(
    tmp_path: Path, client: Client, path: str, admin: User, agent: Agent
) -> None:
    catalog = tmp_path / "prices.json"
    models = ("gpt-5.4-mini", "gpt-5.4-mini-2026-03-17")
    row = """{"litellm_provider":"openai","mode":"chat",
        "input_cost_per_token":7.5e-7,"output_cost_per_token":4.5e-6,
        "cache_read_input_token_cost":7.5e-8,"input_cost_per_token_batches":3.75e-7,
        "output_cost_per_token_flex":2.25e-6,"cache_read_input_token_cost_priority":1.5e-7,
        "regional_processing_uplift_multiplier_eu":1.1,"fedramp_uplift_multiplier":1.1,
        "openai_provider_config":{"fedramp_uplift_multiplier":1.1},
        "search_context_cost_per_query":{"search_context_size_high":0.01}}"""
    catalog.write_text("{" + ",".join(f'"{model}":{row}' for model in models) + "}")
    call_command("import_model_prices", str(catalog))
    for model in models:
        price = ModelPrice.objects.get(provider="openai", model=model)
        assert (price.input_price, price.output_price, price.cache_read_price) == (
            Decimal("0.75"),
            Decimal("4.50"),
            Decimal("0.075"),
        )
        assert price.ignored_fields == [
            "cache_read_input_token_cost_priority",
            "fedramp_uplift_multiplier",
            "input_cost_per_token_batches",
            "output_cost_per_token_flex",
            "regional_processing_uplift_multiplier_eu",
            "search_context_cost_per_query",
        ]
    client.force_login(admin)
    page = client.get(PRICES).content
    assert b"standard tier, token cost only" in page and b"input_cost_per_token_batches" in page
    settings = f"/agents/{agent.pk}/connection/"
    assert b'value="unknown" selected' in client.get(settings).content
    form = {"action": "policy", "policy": "{}", "default_provider": "openai"}
    assert client.post(settings, form | {"service_tier": "priority"}).status_code == 400
    assert client.post(settings, form).status_code == 302
    event = USAGE | {"model": models[1]}
    call(client, path, "POST", event | {"service_tier": False}, 400)
    assert call(client, path, "POST", event)["pricing_status"] == "unpriced"
    assert UsageEvent.objects.get().usd is None
    assert client.post(settings, form | {"service_tier": "standard"}).status_code == 302
    assert b'value="standard" selected' in client.get(settings).content
    assert call(client, path, "POST", event)["replayed"]
    result = call(client, path, "POST", event | {"key": "u2"})
    assert result["unpriced_count"] == 1 and result["pricing_status"] == "priced"
    saved = UsageEvent.objects.get(key="u2")
    assert saved.provider == "openai" and saved.price == ModelPrice.objects.get(model=models[1])
    assert saved.usd == Decimal("0.000600000000")
    assert (
        call(client, path, "POST", event | {"key": "u4", "service_tier": "priority"})[
            "pricing_status"
        ]
        == "unpriced"
    )
    assert b"standard tier, token cost only" in client.get(f"/runs/{saved.run_id}/").content
    assert (
        call(client, path, "POST", event | {"key": "u3", "model": models[1] + "x"})[
            "pricing_status"
        ]
        == "unpriced"
    )


def test_optional_services_are_exact_and_versioned(tmp_path: Path, db: None) -> None:
    catalog = tmp_path / "prices.json"
    fields = (
        "regional_endpoint_uplift_multiplier",
        "regional_processing_uplift_multiplier_us",
        "file_search_cost_per_1k_calls",
        "file_search_cost_per_gb_per_day",
        "search_free_requests",
        "web_search_billing_unit",
        "cache_creation_input_token_cost_batches",
    )
    rows: dict[str, dict[str, object]] = {
        key: {"litellm_provider": "test", "input_cost_per_token": 0, key: 1} for key in fields
    }
    rows["nested"] = {
        "litellm_provider": "test",
        "input_cost_per_token": 0,
        "openai_provider_config": {"fedramp_uplift_multiplier": 1},
    }
    catalog.write_text(json.dumps(rows))
    call_command("import_model_prices", str(catalog))
    for key in fields:
        assert ModelPrice.objects.get(provider="test", model=key).ignored_fields == [key]
    assert ModelPrice.objects.get(model="nested").ignored_fields == ["fedramp_uplift_multiplier"]
    del rows[fields[0]][fields[0]]
    rows[fields[1]]["regional_processing_uplift_multiplier_unknown"] = 1
    catalog.write_text(json.dumps(rows))
    report = StringIO()
    call_command("import_model_prices", str(catalog), stdout=report)
    assert "Imported 1, unchanged 6, skipped 1" in report.getvalue()
    assert ModelPrice.objects.get(model=fields[0], effective_to=None).ignored_fields == []
    assert ModelPrice.objects.get(model=fields[1]).effective_to is None


def test_zero_imports_need_company_confirmation(
    tmp_path: Path,
    client: Client,
    path: str,
    admin: User,
    approver: User,
    other_admin: User,
    other_agent: Agent,
    agent: Agent,
) -> None:
    catalog = tmp_path / "prices.json"
    catalog.write_text("""{
        "mock":{"litellm_provider":"test","input_cost_per_token":0,"output_cost_per_token":0},
        "partial":{"litellm_provider":"test","input_cost_per_token":0,"output_cost_per_token":null},
        "optional":{"litellm_provider":"test","input_cost_per_token":0,"input_cost_per_token_flex":0}
    }""")
    call_command("import_model_prices", str(catalog))
    event = USAGE | {"provider": "test"}
    assert call(client, path, "POST", event)["pricing_status"] == "unpriced"
    partial = event | {"key": "partial", "model": "partial", "outputs": 0}
    assert call(client, path, "POST", partial)["pricing_status"] == "unpriced"
    price = ModelPrice.objects.get(model="mock")
    form = {"confirm_free": price.pk}
    client.force_login(approver)
    assert client.post(PRICES, form).status_code == 403
    client.force_login(admin)
    assert b"Unpriced until confirmed free" in client.get(PRICES).content
    assert client.post(PRICES, {"confirm_free": rate(model="paid").pk}).status_code == 404
    assert client.post(PRICES, form).status_code == 302
    assert client.post(PRICES, form).status_code == 302
    assert AuditEntry.objects.filter(action="free price confirmed", actor=admin).count() == 1
    assert b"Confirmed free for this company" in client.get(PRICES).content
    assert call(client, path, "POST", event)["pricing_status"] == "unpriced"
    assert UsageEvent.objects.get(key="u1").usd is None
    assert call(client, path, "POST", event | {"key": "free"})["pricing_status"] == "priced"
    assert UsageEvent.objects.get(key="free").usd == Decimal(0)
    optional = ModelPrice.objects.get(model="optional")
    assert client.post(PRICES, {"confirm_free": optional.pk}).status_code == 302
    scoped = event | {"model": "optional", "key": "tier"}
    assert call(client, path, "POST", scoped)["pricing_status"] == "unpriced"
    configure(agent, admin, "policy", Policy(), service_tier="standard")
    assert call(client, path, "POST", scoped | {"key": "standard"})["pricing_status"] == "priced"
    client.force_login(other_admin)
    assert b"Confirmed free for this company" not in client.get(PRICES).content
    run = Run.objects.create(
        company=other_agent.company, agent=other_agent, trace=uuid4(), context={}
    )
    exchange(configure(other_agent, other_admin, "rotate"), run.trace, Usage.model_validate(event))
    assert UsageEvent.objects.get(run=run).usd is None
    catalog.write_text(
        catalog.read_text().replace('"output_cost_per_token":0', '"output_cost_per_token":null')
    )
    call_command("import_model_prices", str(catalog))
    client.force_login(admin)
    assert client.post(PRICES, form).status_code == 404
    assert call(client, path, "POST", event | {"key": "new"})["pricing_status"] == "unpriced"
