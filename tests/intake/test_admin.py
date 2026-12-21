from django.test import Client

from accounts.models import User
from agents.models import Agent
from audit.models import AuditEntry
from intake.models import Shop
from tests.intake.conftest import DOMAIN


def test_platform_staff_connect_a_shop_to_a_company_and_its_agent(
    admin_client: Client, agent: Agent, other_agent: Agent
) -> None:
    form = {"company": agent.company_id, "agent": other_agent.pk, "domain": DOMAIN}
    response = admin_client.post("/admin/intake/shop/add/", form)
    assert "must belong to the same company" in response.content.decode()
    assert (
        admin_client.post("/admin/intake/shop/add/", form | {"agent": agent.pk}).status_code == 302
    )
    assert Shop.objects.get().agent == agent


def test_adding_and_changing_a_shop_is_recorded(
    admin_client: Client, admin_user: User, shop: Shop
) -> None:
    second = Agent.objects.create(company=shop.company, name="Second agent")
    form = {"company": shop.company_id, "agent": shop.agent_id, "domain": "new-shop.myshopify.com"}
    admin_client.post("/admin/intake/shop/add/", form)
    form = {"company": shop.company_id, "agent": second.pk, "domain": shop.domain}
    admin_client.post(f"/admin/intake/shop/{shop.pk}/change/", form)
    changed, added = AuditEntry.objects.all()
    assert (added.company, added.actor, added.action) == (shop.company, admin_user, "created")
    assert added.changes["domain"] == {"from": None, "to": "new-shop.myshopify.com"}
    assert (changed.action, changed.target_type, changed.target_id) == (
        "updated",
        "intake.shop",
        shop.pk,
    )
    assert changed.changes["agent"] == {"from": shop.agent_id, "to": second.pk}


def test_django_admin_refuses_to_move_a_shop_to_another_company(
    admin_client: Client, shop: Shop, other_agent: Agent
) -> None:
    form = {"company": other_agent.company_id, "agent": other_agent.pk, "domain": shop.domain}
    response = admin_client.post(f"/admin/intake/shop/{shop.pk}/change/", form)
    assert "The company of a shop cannot be changed." in response.content.decode()
    assert Shop.objects.get().company == shop.company
    assert not AuditEntry.objects.exists()


def test_django_admin_does_not_offer_delete_for_a_shop(admin_client: Client, shop: Shop) -> None:
    base = "/admin/intake/shop/"
    assert "/delete/" not in admin_client.get(f"{base}{shop.pk}/change/").content.decode()
    assert "delete_selected" not in admin_client.get(base).content.decode()
    assert admin_client.post(f"{base}{shop.pk}/delete/", {"post": "yes"}).status_code == 403
    assert Shop.objects.filter(pk=shop.pk).exists()
