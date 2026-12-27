"""One-hop exact aliases, validity windows, and company-specific target pricing."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from accounts.models import Company, User
from agents.models import Agent
from runtime.models import ModelAlias, ModelPrice, Run, UsageEvent
from runtime.pricing import price_for
from runtime.schema import Usage
from runtime.services import configure, exchange, history
from tests.test_pricing import USAGE, rate


def test_retarget_preserves_original_id_cost_and_replay(agent: Agent, admin: User) -> None:
    first = rate(model="one")
    second = rate(model="two", input_price=9)
    call_command("add_model_alias", "test", "original-2026-01-01", "one")
    alias = ModelAlias.objects.get()
    run = Run.objects.create(company=agent.company, agent=agent, trace=uuid4(), context={})
    name = alias.alias
    assert price_for(run, "test", name, alias.effective_from - timedelta(microseconds=1)) is None
    assert price_for(run, "test", name, alias.effective_from) == first
    for unknown in ("original", "original-2026-01-02", name.upper(), "one-2026-01-01"):
        assert price_for(run, "test", unknown, timezone.now()) is None
    assert price_for(run, "other", name, timezone.now()) is None
    token = configure(agent, admin, "rotate")
    data = USAGE | {"provider": "test", "model": name}
    exchange(token, run.trace, Usage.model_validate(data))
    start = timezone.now()
    end = start + timedelta(days=1)
    call_command(
        "add_model_alias",
        "test",
        name,
        "two",
        "--start",
        start.isoformat(),
        "--end",
        end.isoformat(),
    )
    alias.refresh_from_db()
    assert alias.effective_to == start
    assert price_for(run, "test", name, start - timedelta(microseconds=1)) == first
    assert price_for(run, "test", name, start) == second
    assert price_for(run, "test", name, end) is None
    assert exchange(token, run.trace, Usage.model_validate(data))["replayed"]
    exchange(token, run.trace, Usage.model_validate(data | {"key": "u2"}))
    events = list(UsageEvent.objects.order_by("pk").values_list("model", "price", "usd"))
    assert events == [(name, first.pk, Decimal("0.0006")), (name, second.pk, Decimal("0.0021"))]
    assert [h.changes["model"] for h in history(run)] == [name, name]


def test_exact_before_alias_and_company_before_shared(
    company: Company, other_company: Company
) -> None:
    shared = rate(model="target")
    override = rate(company, model="target")
    call_command("add_model_alias", "test", "name", "target")
    run = Run(company=company)
    other = Run(company=other_company)
    assert price_for(run, "test", "name", timezone.now()) == override
    assert price_for(other, "test", "name", timezone.now()) == shared
    exact = rate(model="name")
    assert price_for(run, "test", "name", timezone.now()) == exact
    exact_override = rate(company, model="name")
    assert price_for(run, "test", "name", timezone.now()) == exact_override
    assert price_for(other, "test", "name", timezone.now()) == exact


def test_alias_rejects_missing_or_cross_scope_target_and_preserves_previous(
    company: Company,
) -> None:
    rate(model="valid")
    rate(company, model="private")
    rate(provider="other", model="wrong")
    call_command("add_model_alias", "test", "name", "valid")
    call_command("add_model_alias", "test", "name", "valid")
    for target in ("absent", "wrong", "private", "name"):
        with pytest.raises(CommandError, match="direct shared price"):
            call_command("add_model_alias", "test", "name", target)
    with pytest.raises(CommandError, match="timezone"):
        call_command("add_model_alias", "test", "new", "valid", "--start", "2026-01-01")
    with pytest.raises(CommandError, match="Invalid"):
        call_command("add_model_alias", "@legacy", "name", "valid")
    assert ModelAlias.objects.get().effective_to is None


def test_direct_inserts_reject_chains_in_both_orders_cycles_and_overlap(db: None) -> None:
    for name in ("one", "two", "three"):
        rate(model=name)
    alias = ModelAlias.objects.create(provider="test", alias="one", target="two")
    for source, target in (
        ("two", "three"),
        ("three", "one"),
        ("two", "one"),
        ("one", "three"),
        ("three", "three"),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            ModelAlias.objects.create(provider="test", alias=source, target=target)
    with pytest.raises(IntegrityError, match="new alias version"), transaction.atomic():
        ModelAlias.objects.filter(pk=alias.pk).update(target="three")
    end = timezone.now()
    ModelAlias.objects.filter(pk=alias.pk).update(effective_to=end)
    ModelAlias.objects.create(provider="test", alias="two", target="three", effective_from=end)


@pytest.mark.django_db(transaction=True)
def test_target_must_cover_interval_even_across_import_versions() -> None:
    start = timezone.now()
    switch = start + timedelta(days=1)
    end = switch + timedelta(days=1)
    first = rate(effective_from=start, effective_to=switch)
    last = rate(effective_from=switch, effective_to=end)
    with pytest.raises(IntegrityError, match="Missing shared alias target"):
        ModelAlias.objects.create(
            provider="test", alias="name", target="mock", effective_from=start
        )
    ModelAlias.objects.create(
        provider="test", alias="name", target="mock", effective_from=start, effective_to=end
    )
    with pytest.raises(IntegrityError, match="without a price"), transaction.atomic():
        ModelPrice.objects.filter(pk=first.pk).delete()
    with transaction.atomic():
        new_start = switch + timedelta(hours=1)
        ModelPrice.objects.filter(pk=last.pk).update(effective_to=new_start)
        replacement = rate(effective_from=new_start, effective_to=end)
    assert price_for(Run(), "test", "name", new_start) == replacement


@pytest.mark.django_db(transaction=True)
def test_concurrent_alias_creations_cannot_build_chain() -> None:
    rate(model="second")
    rate(model="third")
    ready = Barrier(2, timeout=10)

    def attempt(pair: tuple[str, str]) -> bool:
        try:
            ready.wait()
            call_command("add_model_alias", "test", *pair)
            return True
        except CommandError:
            return False
        finally:
            connection.close()

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, [("first", "second"), ("second", "third")])) == 1
    assert ModelAlias.objects.count() == 1
