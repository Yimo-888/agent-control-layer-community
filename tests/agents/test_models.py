from collections.abc import Callable

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from accounts.models import BulkUpdateError, Company, Team
from agents.models import Agent, Status


def test_new_agent_starts_paused(company: Company) -> None:
    assert Agent.objects.create(company=company, name="New").status == Status.PAUSED


def test_agent_is_shown_by_its_name(agent: Agent) -> None:
    assert str(agent) == "Order checker"


def test_agent_name_is_unique_inside_a_company(agent: Agent) -> None:
    with pytest.raises(IntegrityError):
        Agent.objects.create(company=agent.company, name=agent.name)


def test_two_companies_can_use_the_same_agent_name(agent: Agent, other_company: Company) -> None:
    Agent.objects.create(company=other_company, name=agent.name)
    assert Agent.objects.filter(name=agent.name).count() == 2


def test_agent_can_be_saved_with_a_team_of_its_company(agent: Agent, team: Team) -> None:
    agent.team = team
    agent.save()
    assert Agent.objects.get().team == team


def test_agent_cannot_be_saved_with_a_team_of_another_company(
    agent: Agent, other_team: Team
) -> None:
    agent.team = other_team
    with pytest.raises(ValidationError, match="must belong to the same company"):
        agent.save()
    assert Agent.objects.get().team is None


@pytest.mark.parametrize(
    "change",
    [
        lambda: Agent.objects.update(status=Status.PAUSED),
        lambda: Agent.objects.bulk_update(list(Agent.objects.all()), ["status"]),
    ],
    ids=["update", "bulk_update"],
)
def test_bulk_changes_that_skip_save_are_refused(
    agent: Agent, change: Callable[[], object]
) -> None:
    with pytest.raises(BulkUpdateError), transaction.atomic():
        change()
    assert Agent.objects.get().status == Status.ACTIVE
