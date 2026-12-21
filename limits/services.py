"""Order limits in USD: set them, look them up, and decide whether an order needs approval."""

from decimal import Decimal

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models

from accounts.models import Company, Team, User
from accounts.services import company_for
from agents.models import Agent
from audit.services import save_change

CURRENCY = "USD"
Holder = Company | Team | Agent | User


class Decision(models.TextChoices):
    """What the rules engine says about one order. Everything except ALLOW goes to approval."""

    ALLOW = "allow"
    INVALID_AMOUNT = "invalid_amount", "Invalid amount"
    WRONG_CURRENCY = "wrong_currency", "Wrong currency"
    NO_LIMIT = "no_limit", "No limit set"
    OVER_LIMIT = "over_limit", "Over the limit"


def set_limit(holder: Holder, amount: Decimal | None, actor: User | AnonymousUser) -> None:
    """Set the order limit of a company, team, agent or person. None removes it.

    Only an admin of the same company may do this. The change and its audit entry are saved
    in one transaction. Raises ValidationError for an amount that is zero, negative, not a
    number, has more than two decimal places, or is too large.
    """
    company = holder if isinstance(holder, Company) else holder.company
    if company is None or company_for(actor, admin_only=True) != company:
        raise PermissionDenied("Only an admin of the company can change its limits.")
    amount = holder._meta.get_field("order_limit").clean(amount, holder)
    if amount == 0:
        raise ValidationError("A limit must be more than zero.")
    if amount is not None:
        amount = amount.quantize(Decimal("0.01"))  # the audit entry shows it as it is stored
    save_change(holder, "order_limit", amount, company=company, actor=actor, action="limit changed")


def limit_for(agent: Agent) -> tuple[Decimal | None, Agent | Team | Company | None]:
    """Return the order limit in USD that applies to the agent, and the level it comes from.

    The first level with a limit wins: agent, the agent's team, company. The result is
    (None, None) when no level has a limit. This is the only place that knows the order.
    It reads the objects it is given and runs no query of its own, so load the agent with
    `select_related("team", "company")`.

    A person's limit is not part of the lookup. It says what that approver may approve, and
    only `approvals.services.may_decide` reads it.
    """
    for holder in (agent, agent.team, agent.company):
        if holder is not None and holder.order_limit is not None:
            return holder.order_limit, holder
    return None, None


def decide(agent: Agent, amount: Decimal | None, currency: str) -> Decision:
    """Say whether an order may go ahead, or why it must go to approval.

    An order exactly at the limit is allowed. An amount of None means it could not be read.
    The agent, team and company limits are read from the database now, in one query, so a
    changed limit counts right away.
    """
    if amount is None or not amount.is_finite() or amount < 0:
        return Decision.INVALID_AMOUNT
    if currency != CURRENCY:
        return Decision.WRONG_CURRENCY
    stored = Agent.objects.select_related("team", "company").get(pk=agent.pk)
    limit, _ = limit_for(stored)
    if limit is None:
        return Decision.NO_LIMIT
    return Decision.ALLOW if amount <= limit else Decision.OVER_LIMIT
