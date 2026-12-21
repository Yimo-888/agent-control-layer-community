"""Rules for the approval inbox: when an order needs approval, who may decide, and how."""

from decimal import Decimal

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.translation import gettext

from accounts.models import Role, User
from agents.models import Agent
from approvals.models import Approval, Status
from audit.services import record, save_change
from limits.services import CURRENCY, Decision, decide


class AlreadyDecidedError(Exception):
    """Raised when someone decides on an approval that is no longer pending."""


def check_order(
    agent: Agent, order_ref: str, amount: Decimal | str, currency: str
) -> Approval | None:
    """Ask the rules engine about an order. Return None when the order may go ahead.

    Otherwise put the order in the inbox with the engine's reason. `amount` is the amount as
    the shop sent it. If it cannot be read (not a number, negative, more than two decimal
    places, too large), the reason is "invalid amount".
    """
    value = _readable(amount)
    reason = decide(agent, value, currency)
    if reason == Decision.ALLOW:
        return None
    return hold_order(agent, order_ref, value, currency, reason)


def hold_order(
    agent: Agent, order_ref: str, amount: Decimal | str | None, currency: str, reason: str
) -> Approval:
    """Put an order in the inbox: create a pending approval and record it, in one transaction.

    An amount that cannot be read is stored as empty.
    """
    order = {
        "order_ref": order_ref,
        "amount": _readable(amount),
        "currency": currency,
        "reason": reason,
    }
    with transaction.atomic():
        approval = Approval.objects.create(company=agent.company, agent=agent, **order)
        changes = {name: {"from": None, "to": value} for name, value in order.items()}
        record(
            company=agent.company,
            actor=None,
            action="approval requested",
            target=approval,
            changes=changes,
        )
    return approval


def _readable(amount: Decimal | str | None) -> Decimal | None:
    try:
        value: Decimal | None = Approval._meta.get_field("amount").clean(amount, None)
    except ValidationError:
        return None
    return value


def may_open_inbox(user: User | AnonymousUser) -> bool:
    """Admins and approvers work in the inbox. Viewers do not."""
    return isinstance(user, User) and user.role in {Role.ADMIN, Role.APPROVER}


def may_decide(user: User | AnonymousUser, approval: Approval, status: Status) -> bool:
    """Say whether the user may approve or reject this approval.

    An admin of the company may do both, for any amount. An approver may reject any order,
    and may approve only a USD order within their own order limit. An approver with no limit
    of their own cannot approve, and no approver can approve an order whose amount could not
    be read. `limit_for` is not used here on purpose: the agent, team and
    company limits say what an agent may do alone, never what an approver may approve.
    """
    if not isinstance(user, User) or user.company_id != approval.company_id:
        return False
    own_limit = user.order_limit if approval.currency == CURRENCY else None
    amount = approval.amount
    within_own_limit = own_limit is not None and amount is not None and amount <= own_limit
    return user.role == Role.ADMIN or (
        user.role == Role.APPROVER and (status == Status.REJECTED or within_own_limit)
    )


def resolve(approval: Approval, status: Status, actor: User | AnonymousUser) -> None:
    """Approve or reject a pending approval and record it, in one transaction.

    A decision is final. Raises PermissionDenied if the actor may not make it, and
    AlreadyDecidedError if the approval is no longer pending.
    """
    if not may_decide(actor, approval, status):
        raise PermissionDenied("You cannot make this decision.")
    with transaction.atomic():
        locked = Approval.objects.select_for_update().get(pk=approval.pk)
        if locked.status != Status.PENDING:
            raise AlreadyDecidedError(
                gettext("Order %(order)s was already %(status)s.")
                % {"order": locked.order_ref, "status": gettext(locked.status)}
            )
        save_change(locked, "status", status, company=locked.company, actor=actor, action=status)
