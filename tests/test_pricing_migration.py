"""Exercise the real upgrade from the original runtime tables on PostgreSQL."""

from collections.abc import Mapping
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client

from accounts.models import User
from agents.models import Agent, Status
from audit.models import AuditEntry
from runtime.models import Connection, ModelPrice, Run, UsageEvent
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
        with pytest.raises(
            DatabaseError, match="Restore a pre-upgrade backup or apply a forward fix"
        ):
            call_command("migrate", "runtime", "0001", verbosity=0)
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
        )

    charged = snapshot()
    try:
        call_command("migrate", "runtime", "0002", verbosity=0)
        assert snapshot() == charged
        with pytest.raises(DatabaseError, match="Cannot reverse runtime 0002 while UsageEvent"):
            call_command("migrate", "runtime", "0001", verbosity=0)
        assert snapshot() == charged
    finally:
        call_command("migrate", "runtime", verbosity=0)
    assert snapshot() == charged
    assert not conflicts(company).exists() and charge(second, admin).usd == first.usd
