"""Two limit changes at the same moment, each on its own database connection."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from django.db import connection

from accounts.models import User
from agents.models import Agent
from audit.models import AuditEntry
from limits.services import set_limit


@pytest.mark.django_db(transaction=True)
def test_two_limit_changes_at_once_are_recorded_one_after_the_other(
    agent: Agent, admin: User
) -> None:
    both_ready = Barrier(2, timeout=10)

    def change(amount: str) -> None:
        try:
            holder, actor = Agent.objects.get(pk=agent.pk), User.objects.get(pk=admin.pk)
            both_ready.wait()
            set_limit(holder, Decimal(amount), actor)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(change, ["100.00", "200.00"]))

    first, second = (entry.changes["order_limit"] for entry in AuditEntry.objects.order_by("pk"))
    assert first["from"] is None
    assert second["from"] == first["to"]
    assert Agent.objects.get().order_limit == Decimal(second["to"])
