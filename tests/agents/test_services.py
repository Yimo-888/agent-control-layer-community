from unittest.mock import patch

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied

from accounts.models import Company, Role, User
from agents.models import Agent, Status
from agents.services import AgentNotRunnableError, may_set_status, runnable_agent, set_status
from audit.models import AuditEntry
from tests.conftest import make_user


def test_pausing_changes_the_status_and_is_recorded(agent: Agent, admin: User) -> None:
    set_status(agent, Status.PAUSED, admin)
    entry = AuditEntry.objects.get()
    assert Agent.objects.get().status == Status.PAUSED
    assert (entry.company, entry.actor, entry.action) == (agent.company, admin, "paused")
    assert (entry.target_type, entry.target_id) == ("agents.agent", agent.pk)
    assert entry.changes == {"status": {"from": "active", "to": "paused"}}


def test_resuming_changes_the_status_and_is_recorded(agent: Agent, admin: User) -> None:
    set_status(agent, Status.PAUSED, admin)
    set_status(agent, Status.ACTIVE, admin)
    assert Agent.objects.get().status == Status.ACTIVE
    newest = AuditEntry.objects.latest("pk")
    assert newest.action == "resumed"
    assert newest.changes == {"status": {"from": "paused", "to": "active"}}


@pytest.mark.parametrize(
    ("role", "pause", "resume"),
    [(Role.ADMIN, True, True), (Role.APPROVER, True, False), (Role.VIEWER, False, False)],
)
def test_admins_and_approvers_may_pause_and_only_admins_may_resume(
    company: Company, role: Role, pause: bool, resume: bool
) -> None:
    user = make_user(company, role)
    assert may_set_status(user, Status.PAUSED) is pause
    assert may_set_status(user, Status.ACTIVE) is resume


@pytest.mark.parametrize("status", Status)
def test_logged_out_user_may_not_pause_or_resume(status: Status) -> None:
    assert not may_set_status(AnonymousUser(), status)


def test_approver_pauses_an_agent_and_it_is_recorded(agent: Agent) -> None:
    approver = make_user(agent.company, Role.APPROVER)
    set_status(agent, Status.PAUSED, approver)
    assert Agent.objects.get().status == Status.PAUSED
    entry = AuditEntry.objects.get()
    assert (entry.actor, entry.action) == (approver, "paused")


@pytest.mark.parametrize(
    ("role", "status"),
    [(Role.APPROVER, Status.ACTIVE), (Role.VIEWER, Status.ACTIVE), (Role.VIEWER, Status.PAUSED)],
)
def test_role_that_may_not_change_the_status_is_refused(
    agent: Agent, admin: User, role: Role, status: Status
) -> None:
    before = Status.PAUSED if status == Status.ACTIVE else Status.ACTIVE
    set_status(agent, before, admin)
    with pytest.raises(PermissionDenied):
        set_status(agent, status, make_user(agent.company, role))
    assert Agent.objects.get().status == before


def test_setting_the_same_status_again_records_nothing(agent: Agent, admin: User) -> None:
    set_status(agent, Status.ACTIVE, admin)
    assert not AuditEntry.objects.exists()


def test_actor_from_another_company_cannot_pause(agent: Agent, other_admin: User) -> None:
    with pytest.raises(ValueError, match="user of the company"):
        set_status(agent, Status.PAUSED, other_admin)
    assert Agent.objects.get().status == Status.ACTIVE
    assert not AuditEntry.objects.exists()


def test_pause_is_undone_when_the_audit_entry_cannot_be_written(agent: Agent, admin: User) -> None:
    with patch("audit.services.record", side_effect=RuntimeError), pytest.raises(RuntimeError):
        set_status(agent, Status.PAUSED, admin)
    assert Agent.objects.get().status == Status.ACTIVE


def test_new_agent_may_not_start_a_run_until_an_admin_resumes_it(
    company: Company, admin: User
) -> None:
    new = Agent.objects.create(company=company, name="New")
    with pytest.raises(AgentNotRunnableError):
        runnable_agent(company, new.pk)
    set_status(new, Status.ACTIVE, admin)
    assert runnable_agent(company, new.pk) == new


def test_active_agent_may_start_a_run(agent: Agent) -> None:
    assert runnable_agent(agent.company, agent.pk) == agent


def test_pausing_stops_new_runs_right_away(agent: Agent, admin: User) -> None:
    loaded_before_the_pause = Agent.objects.get(pk=agent.pk)
    set_status(agent, Status.PAUSED, admin)
    assert loaded_before_the_pause.status == Status.ACTIVE
    with pytest.raises(AgentNotRunnableError):
        runnable_agent(loaded_before_the_pause.company, loaded_before_the_pause.pk)


def test_resumed_agent_may_start_a_run_again(agent: Agent, admin: User) -> None:
    set_status(agent, Status.PAUSED, admin)
    set_status(agent, Status.ACTIVE, admin)
    assert runnable_agent(agent.company, agent.pk) == agent


def test_agent_of_another_company_may_not_be_run(agent: Agent, other_agent: Agent) -> None:
    with pytest.raises(AgentNotRunnableError):
        runnable_agent(agent.company, other_agent.pk)


def test_unknown_agent_may_not_be_run(agent: Agent) -> None:
    with pytest.raises(AgentNotRunnableError):
        runnable_agent(agent.company, agent.pk + 1)
