import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from accounts.models import BulkUpdateError
from agents.models import Agent
from intake.models import Run, Shop, Status
from tests.intake.conftest import DOMAIN


def make_run(shop: Shop, order_id: int = 1001) -> Run:
    return Run.objects.create(company=shop.company, shop=shop, agent=shop.agent, order_id=order_id)


def test_shop_is_named_after_its_domain_and_a_new_run_is_running(shop: Shop) -> None:
    run = make_run(shop)
    assert str(shop) == DOMAIN
    assert (str(run), run.status) == ("Run for order 1001", Status.RUNNING)


def test_shop_cannot_use_an_agent_of_another_company(agent: Agent, other_agent: Agent) -> None:
    with pytest.raises(ValidationError, match="must belong to the same company"):
        Shop.objects.create(company=agent.company, agent=other_agent, domain=DOMAIN)


def test_shop_cannot_be_moved_to_another_company(shop: Shop, other_agent: Agent) -> None:
    company = shop.company
    shop.company, shop.agent = other_agent.company, other_agent
    with pytest.raises(ValidationError, match="company of a shop cannot be changed"):
        shop.save()
    assert Shop.objects.get(pk=shop.pk).company == company


def test_shop_domain_belongs_to_one_company_only(shop: Shop, other_agent: Agent) -> None:
    with pytest.raises(ValidationError, match="already exists"):
        Shop.objects.create(company=other_agent.company, agent=other_agent, domain=DOMAIN)


def test_bulk_change_of_shops_is_refused(shop: Shop, other_agent: Agent) -> None:
    with pytest.raises(BulkUpdateError):
        Shop.objects.update(agent=other_agent)


def test_database_refuses_a_second_run_for_the_same_order(shop: Shop) -> None:
    make_run(shop)
    with pytest.raises(IntegrityError), transaction.atomic():
        make_run(shop)
    assert Run.objects.count() == 1


def test_same_order_id_in_another_shop_gets_its_own_run(shop: Shop, other_shop: Shop) -> None:
    make_run(shop)
    make_run(other_shop)
    assert Run.objects.count() == 2
