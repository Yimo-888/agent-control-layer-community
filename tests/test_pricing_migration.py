"""Exercise the real upgrade from the original runtime tables on PostgreSQL."""

import json
from collections.abc import Mapping
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.utils import timezone
from django.utils.crypto import salted_hmac

from accounts.models import User
from agents.models import Agent, Status
from audit.models import AuditEntry
from runtime.models import Connection, ModelAlias, ModelPrice, Run, UsageEvent
from runtime.pricing import conflicts
from runtime.schema import Usage
from runtime.services import configure, exchange
from tests.test_pricing import PRICES, USAGE


@pytest.mark.django_db(transaction=True)
def test_unpriced_usage_alone_blocks_schema_rollback(agent: Agent, admin: User) -> None:
    run = Run.objects.create(company=agent.company, agent=agent, trace=uuid4(), context={})
    exchange(configure(agent, admin, "rotate"), run.trace, Usage.model_validate(USAGE))
    assert UsageEvent.objects.get().usd is None
    try:
        with pytest.raises(DatabaseError, match="Cannot reverse runtime 0005"):
            call_command("migrate", "runtime", "0004", verbosity=0)
    finally:
        call_command("migrate", "runtime", verbosity=0)
    run.refresh_from_db()
    assert run.unpriced_count == 1 and UsageEvent.objects.get().run == run


@pytest.mark.django_db(transaction=True)
def test_migrate_conflicting_rates_and_resolve(
    client: Client, admin: User, agent: Agent, other_agent: Agent, other_admin: User
) -> None:
    company = agent.company
    second = Agent.objects.create(company=company, name="Second", status=Status.ACTIVE)
    before = [("runtime", "0001_initial")]
    executor = MigrationExecutor(connection)
    executor.migrate(before)
    old = executor.loader.project_state(before).apps
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'")
            assert cursor.fetchone() == (1,)
        for owner, price in ((agent, "1.5"), (second, "4"), (other_agent, "9")):
            old.get_model("runtime", "Connection").objects.create(
                agent_id=owner.pk, policy={"prices": {"mock": [price, "3"], "same": ["2", "4"]}}
            )
        past = old.get_model("runtime", "Run").objects.create(
            agent_id=agent.pk,
            company_id=company.pk,
            trace=uuid4(),
            context={},
            calls=3,
            usd=Decimal("0.12"),
            priced=False,
        )
        for fields in ({"usd": "0.12"}, {"model": "missing"}, {"model": "missing2"}):
            AuditEntry.objects.create(
                company=company,
                action="usage",
                target_type="runtime.run",
                target_id=past.pk,
                target_label="old",
                changes=fields,
            )
    finally:
        call_command("migrate", "runtime", verbosity=0)
    historical = Run.objects.get(pk=past.pk)
    assert historical.unpriced_count == 2 and historical.usd == Decimal("0.12")
    assert not historical.priced and AuditEntry.objects.filter(action="usage").count() == 3
    assert ModelPrice.objects.filter(company=company, model="same").count() == 1
    assert conflicts(company).count() == 2 and not conflicts(other_agent.company).exists()
    assert set(Connection.objects.values_list("service_tier", flat=True)) == {"unknown"}
    client.force_login(admin)
    for owner, price in ((agent, "1.5"), (second, "4")):
        settings = f"/agents/{owner.pk}/connection/"
        form = {"action": "policy", "policy": '{"prices":{},"max_calls":12}'}
        assert client.post(settings, form).status_code == 302
        assert Connection.objects.get(agent=owner).policy == {
            "prices": {"mock": [price, "3"], "same": ["2", "4"]},
            "max_calls": 12,
        }

    def charge(owner: Agent, actor: User, model: str = "mock") -> UsageEvent:
        run = Run.objects.create(company=owner.company, agent=owner, trace=uuid4(), context={})
        exchange(
            configure(owner, actor, "rotate"),
            run.trace,
            Usage.model_validate(USAGE | {"model": model}),
        )
        return UsageEvent.objects.get(run=run)

    first = charge(agent, admin)
    assert first.usd == Decimal("0.0006")
    assert charge(second, admin).usd == Decimal("0.0011")
    assert charge(other_agent, other_admin).usd == Decimal("0.0021")
    client.force_login(other_admin)
    assert client.post(PRICES, {"resolve": first.price_id}).status_code == 404
    client.force_login(admin)
    warning = b"Conflicting legacy rates"
    settings = f"/agents/{second.pk}/connection/"
    page = client.get(PRICES).content
    assert warning in page and warning in client.get(settings).content
    for owner in (agent, second):
        assert f"{owner.name} · @legacy/{owner.pk}".encode() in page
    assert client.post(PRICES, {"resolve": first.price_id}).status_code == 302
    assert warning not in client.get(settings).content and not conflicts(company).exists()
    assert charge(second, admin).usd == first.usd
    assert client.post(PRICES, {"resolve": first.price_id}).status_code == 404
    assert AuditEntry.objects.filter(action="legacy price resolved", actor=admin).count() == 1
    assert charge(second, admin, "missing").usd is None

    def snapshot() -> tuple[list[Mapping[str, object]], ...]:
        return (
            list(ModelPrice.objects.order_by("pk").values()),
            list(UsageEvent.objects.order_by("pk").values()),
            list(Run.objects.order_by("pk").values()),
            list(AuditEntry.objects.order_by("pk").values()),
        )

    charged = snapshot()
    try:
        with pytest.raises(DatabaseError, match="Cannot reverse runtime 0005"):
            call_command("migrate", "runtime", "0002", verbosity=0)
        assert snapshot() == charged
    finally:
        call_command("migrate", "runtime", verbosity=0)
    assert snapshot() == charged
    assert not conflicts(company).exists() and charge(second, admin).usd == first.usd


@pytest.mark.django_db(transaction=True)
def test_phase_one_costs_and_generic_write_survive_upgrade_and_downgrade(
    agent: Agent,
    admin: User,
) -> None:
    before = [("runtime", "0003_migrate_policy_prices")]
    old = MigrationExecutor(connection).loader.project_state(before).apps
    prices = old.get_model("runtime", "ModelPrice").objects
    events = old.get_model("runtime", "UsageEvent").objects
    token = configure(agent, admin, "rotate")
    payload = USAGE | {"provider": "test"}
    amount = Decimal("0.0005")

    def snapshot() -> tuple[list[Mapping[str, object]], ...]:
        return (
            list(prices.order_by("pk").values()),
            list(events.order_by("pk").values()),
            list(AuditEntry.objects.order_by("pk").values()),
            list(Run.objects.order_by("pk").values()),
        )

    try:
        call_command("migrate", "runtime", "0003", verbosity=0)
        run = Run.objects.create(
            company=agent.company,
            agent=agent,
            trace=uuid4(),
            context={},
            calls=1,
            inputs=200,
            outputs=100,
            usd=amount,
            checkpoint="u1",
        )
        price = prices.create(
            provider="test",
            model="mock",
            source="import",
            input_price=1,
            output_price=3,
            cache_write_price=7,
        )
        events.create(
            company_id=agent.company_id,
            run_id=run.pk,
            key="u1",
            provider="test",
            model="mock",
            inputs=200,
            outputs=100,
            occurred_at=timezone.now(),
            usd=amount,
            pricing_status="priced",
            price_id=price.pk,
        )
        fingerprint = salted_hmac(
            "runtime", json.dumps(payload, sort_keys=True), algorithm="sha256"
        ).hexdigest()
        AuditEntry.objects.create(
            company=agent.company,
            action="usage",
            target_type="runtime.run",
            target_id=run.pk,
            target_label="old",
            changes=payload
            | dict(
                decision="recorded",
                fingerprint=fingerprint,
                pricing_status="priced",
                price_id=price.pk,
                usd=str(amount),
            ),
        )
        saved = snapshot()
        call_command("migrate", "runtime", verbosity=0)
        assert snapshot() == saved
        event = UsageEvent.objects.get()
        assert event.usage_source == "" and event.cache_write_tokens is None
        assert exchange(token, run.trace, Usage.model_validate(payload))["replayed"]
        assert snapshot() == saved
        call_command("migrate", "runtime", "0002", verbosity=0)
        assert snapshot() == saved
        with pytest.raises(DatabaseError, match="Cannot reverse runtime 0002 while UsageEvent"):
            call_command("migrate", "runtime", "0001", verbosity=0)
        assert snapshot() == saved
    finally:
        call_command("migrate", "runtime", verbosity=0)
    assert snapshot() == saved
    upgraded = ModelPrice.objects.get(pk=price.pk)
    assert upgraded.cache_write_price == 7
    assert upgraded.cache_write_prices == upgraded.long_cache_write_prices == {}


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("dimension", ["5m", "30m", "1h", "12h", "tier", "long_write", "alias"])
def test_new_data_blocks_rollback_even_for_zero_prices(dimension: str) -> None:
    price = ModelPrice(provider="openai", model="target", source="import", input_price=1)
    if dimension == "tier":
        price.context_threshold = 272_000
        price.long_input_price = Decimal(0)
    elif dimension == "long_write":
        price.context_threshold = 272_000
        price.long_cache_write_prices = {"12h": "0"}
    elif dimension != "alias":
        price.cache_write_prices = {dimension: "0"}
    price.save()
    if dimension == "alias":
        ModelAlias.objects.create(provider="openai", alias="name", target="target")
    try:
        with pytest.raises(DatabaseError, match="Cannot reverse runtime 0004"):
            call_command("migrate", "runtime", "0003", verbosity=0)
    finally:
        call_command("migrate", "runtime", verbosity=0)
    price.refresh_from_db()
    assert ModelAlias.objects.count() == int(dimension == "alias")
    assert price.needs_usage_details == (dimension != "alias")
