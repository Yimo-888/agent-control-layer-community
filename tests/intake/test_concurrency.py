"""A pause and a new run at the same moment, each on its own database connection."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import connection, transaction

from accounts.models import User
from agents.models import Agent
from agents.models import Status as AgentStatus
from agents.services import set_status
from approvals.models import AGENT_PAUSED, Approval
from intake.models import Run, Shop, Status
from intake.services import finish_run, start_run
from intake.tasks import handle_order
from tests.intake.conftest import DOMAIN

pytestmark = pytest.mark.django_db(transaction=True)


def start_elsewhere() -> Run | None:
    try:
        return start_run(DOMAIN, 1001, "150.00", "USD")
    finally:
        connection.close()


def pause_elsewhere(agent_id: int, admin_id: int) -> None:
    try:
        agent, admin = Agent.objects.get(pk=agent_id), User.objects.get(pk=admin_id)
        set_status(agent, AgentStatus.PAUSED, admin)
    finally:
        connection.close()


def test_pause_that_arrives_while_a_run_is_being_created_stops_the_run(
    shop: Shop, admin: User
) -> None:
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            set_status(shop.agent, AgentStatus.PAUSED, admin)
            creating = pool.submit(start_elsewhere)
            with pytest.raises(TimeoutError):  # the new run waits until the pause is saved
                creating.result(timeout=0.5)
        assert creating.result(timeout=10) is None
    assert Run.objects.get().status == Status.STOPPED
    assert Approval.objects.get().reason == AGENT_PAUSED


def test_pause_waits_for_a_run_that_is_being_created_and_then_stops_it(
    shop: Shop, admin: User
) -> None:
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            run = start_run(DOMAIN, 1001, "150.00", "USD")
            pausing = pool.submit(pause_elsewhere, shop.agent_id, admin.pk)
            with pytest.raises(TimeoutError):  # the pause waits until the run is created
                pausing.result(timeout=0.5)
        pausing.result(timeout=10)
    assert run is not None
    finish_run(run, "150.00", "USD")
    assert Run.objects.get().status == Status.STOPPED
    assert Approval.objects.get().reason == AGENT_PAUSED


@pytest.mark.parametrize(
    ("agent_status", "run_status"),
    [(AgentStatus.ACTIVE, Status.HELD), (AgentStatus.PAUSED, Status.STOPPED)],
)
def test_two_deliveries_of_one_order_at_once_make_one_run_and_one_approval(
    shop: Shop, admin: User, agent_status: AgentStatus, run_status: Status
) -> None:
    set_status(shop.agent, agent_status, admin)
    both_ready = Barrier(2, timeout=10)

    def handle(_: int) -> None:
        try:
            both_ready.wait()
            handle_order(DOMAIN, 1001, "150.00", "USD")
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(handle, range(2)))

    assert Run.objects.get().status == run_status
    assert Approval.objects.count() == 1
