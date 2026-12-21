"""Rules for pausing, resuming and running agents."""

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied

from accounts.models import Company, Role, User
from agents.models import Agent, Status
from audit.services import save_change

ACTIONS = {Status.PAUSED: "paused", Status.ACTIVE: "resumed"}
ROLES = {Status.PAUSED: {Role.ADMIN, Role.APPROVER}, Status.ACTIVE: {Role.ADMIN}}


class AgentNotRunnableError(Exception):
    """Raised when an agent may not start a new run."""


def may_set_status(user: User | AnonymousUser, status: Status) -> bool:
    """Admins and approvers may pause, as an emergency stop. Only admins may resume."""
    return isinstance(user, User) and user.role in ROLES[status]


def set_status(agent: Agent, status: Status, actor: User | AnonymousUser) -> None:
    """Pause or resume an agent and record it, in one transaction.

    Raises PermissionDenied if the actor's role may not do it.
    Does nothing if the agent already has that status.
    """
    if not may_set_status(actor, status):
        raise PermissionDenied("Your role cannot pause or resume agents.")
    save_change(agent, "status", status, company=agent.company, actor=actor, action=ACTIONS[status])


def runnable_agent(company: Company, agent_id: int) -> Agent:
    """Return the agent if it may start a new run now. Raise AgentNotRunnableError if not.

    Every new run must call this first, inside the transaction that creates the run.
    It reads and locks the agent's row in the database, so a pause counts as soon as
    it is saved, and no pause can slip in between this check and the new run.
    """
    active = Agent.objects.select_for_update().filter(company=company, status=Status.ACTIVE)
    agent = active.filter(pk=agent_id).first()
    if agent is None:
        raise AgentNotRunnableError(f"Agent {agent_id} is paused or not in this company.")
    return agent
