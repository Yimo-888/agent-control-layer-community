from unittest.mock import patch

import pytest
from django.test import Client

from accounts.models import User
from agents.models import Status as AgentStatus
from agents.services import set_status
from approvals.models import AGENT_PAUSED, Approval
from intake.models import Run, Shop, Status
from tests.intake.conftest import DOMAIN, ORDER, ORDER_ID, OTHER_DOMAIN, deliver, order, sign

pytestmark = pytest.mark.usefixtures("eager_tasks")


def test_signed_order_is_accepted_without_login_or_csrf_token(shop: Shop) -> None:
    response = deliver(Client(enforce_csrf_checks=True))
    assert (response.status_code, response.content) == (200, b"")
    run = Run.objects.get()
    assert (run.company, run.order_id, run.status) == (shop.company, ORDER_ID, Status.HELD)
    assert Approval.objects.get().order_ref == str(ORDER_ID)


def test_only_the_shop_and_three_order_fields_are_queued(client: Client, shop: Shop) -> None:
    with patch("intake.views.handle_order.delay") as queued:
        assert deliver(client).status_code == 200
    queued.assert_called_once_with(DOMAIN, order_id=ORDER_ID, amount="150.00", currency="USD")
    assert not Run.objects.exists()


@pytest.mark.parametrize(
    "signature", [sign(ORDER, "another secret"), sign(order(total_price="1.00")), ""]
)
def test_bad_signature_gets_401_with_no_body_and_queues_nothing(
    client: Client, shop: Shop, signature: str
) -> None:
    with patch("intake.views.handle_order.delay") as queued:
        response = deliver(client, signature=signature)
    assert (response.status_code, response.content) == (401, b"")
    queued.assert_not_called()


def test_delivery_without_a_signature_header_gets_401(client: Client, shop: Shop) -> None:
    response = client.post("/shopify/webhooks/orders/", ORDER, content_type="application/json")
    assert (response.status_code, response.content) == (401, b"")
    assert not Run.objects.exists()


def test_same_order_sent_twice_makes_one_run(client: Client, shop: Shop) -> None:
    assert deliver(client).status_code == 200
    assert deliver(client).status_code == 200
    assert Run.objects.count() == 1
    assert Approval.objects.count() == 1


def test_order_goes_to_the_company_of_the_shop_that_sent_it(
    client: Client, shop: Shop, other_shop: Shop
) -> None:
    deliver(client, domain=OTHER_DOMAIN)
    assert Run.objects.get().company == other_shop.company
    assert Approval.objects.get().company == other_shop.company


@pytest.mark.parametrize("body", [b"not json", b"[]", order(id=None)])
def test_signed_body_that_is_not_an_order_gets_400(client: Client, shop: Shop, body: bytes) -> None:
    assert deliver(client, body).status_code == 400
    assert not Run.objects.exists()


def test_order_from_an_unknown_shop_gets_200_and_a_log_line_with_the_domain(
    client: Client, shop: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    assert deliver(client, domain="unknown.myshopify.com").status_code == 200
    assert f"Order {ORDER_ID} was dropped" in caplog.text
    assert "'unknown.myshopify.com'" in caplog.text
    assert not Run.objects.exists()


def test_order_for_a_paused_agent_is_shown_in_the_inbox_as_agent_paused(
    client: Client, shop: Shop, admin: User
) -> None:
    set_status(shop.agent, AgentStatus.PAUSED, admin)
    assert deliver(client).status_code == 200
    assert Run.objects.get().status == Status.STOPPED
    assert Approval.objects.get().reason == AGENT_PAUSED
    client.force_login(admin)
    assert "Agent paused" in client.get("/approvals/").content.decode()


def test_order_with_an_unreadable_amount_is_shown_in_the_inbox(
    client: Client, shop: Shop, admin: User
) -> None:
    deliver(client, order(total_price="about 150"))
    client.force_login(admin)
    page = client.get("/approvals/").content.decode()
    assert "Unreadable" in page
    assert "Invalid amount" in page


def test_endpoint_accepts_post_only(client: Client) -> None:
    assert client.get("/shopify/webhooks/orders/").status_code == 405
