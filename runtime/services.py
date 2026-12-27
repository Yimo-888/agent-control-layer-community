"""The transaction boundary for agent events, policy decisions and human replies."""

import hashlib
import json
import re
import secrets
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from django.utils.crypto import salted_hmac

from accounts.models import Role, User
from agents.models import Agent
from agents.services import runnable_agent
from audit.models import AuditEntry
from audit.services import record
from runtime.costs import calculate_cost
from runtime.models import Connection, Run, Ticket, UsageEvent
from runtime.pricing import price_for
from runtime.schema import LABEL_PATTERN, CreateTicket, Policy, Progress, Read, Start, Usage

type Data = dict[str, Any]
type Message = Read | Progress | Usage | CreateTicket


class Conflict(Exception):
    """A stale or ambiguous operation must not change state."""


def digest(secret: str) -> str:
    """Only a digest of a random 256-bit key reaches the database."""
    return hashlib.sha256(secret.encode()).hexdigest()


def _admin(user: User, agent: Agent) -> None:
    if not user.is_active or user.company_id != agent.company_id or user.role != Role.ADMIN:
        raise PermissionDenied


@transaction.atomic
def configure(
    agent: Agent,
    user: User,
    action: str,
    policy: Policy | None = None,
    *,
    default_provider: str | None = None,
    service_tier: str | None = None,
) -> str:
    """Return the new secret exactly once. Policy changes do not rotate a key."""
    _admin(user, agent)
    Agent.objects.select_for_update().get(pk=agent.pk, company=user.company)
    link, _ = Connection.objects.select_for_update().get_or_create(agent=agent)
    secret = ""
    changes: Data = {}
    if action == "policy" and policy is not None:
        if policy.prices:
            raise Conflict
        updated = policy.model_dump(mode="json", exclude_defaults=True)
        if "prices" in link.policy:
            updated["prices"] = link.policy["prices"]
        link.policy = updated
        changes = {"policy": link.policy}
        if default_provider is not None:
            if default_provider and not re.fullmatch(LABEL_PATTERN, default_provider):
                raise Conflict
            link.default_provider = default_provider
            changes["default_provider"] = default_provider
        if service_tier is not None:
            if service_tier not in Connection.ServiceTier.values:
                raise Conflict
            link.service_tier = service_tier
            changes["service_tier"] = service_tier
    elif action == "rotate":
        secret = secrets.token_urlsafe(32)
        link.digest = digest(secret)
    elif action == "revoke":
        link.digest = None
    else:
        raise Conflict
    link.save()
    record(
        company=agent.company,
        actor=user,
        action=f"connection {action}",
        target=agent,
        changes=changes,
    )
    return secret


def history(run: Run) -> QuerySet[AuditEntry]:
    """Use the same immutable rows for replay detection and the operator timeline."""
    return AuditEntry.objects.filter(
        company_id=run.company_id, target_type="runtime.run", target_id=run.pk
    ).order_by("pk")


def _log(run: Run, action: str, data: Data, actor: User | None = None) -> None:
    record(company=run.company, actor=actor, action=action, target=run, changes=data)


def _summary(run: Run, policy: Policy) -> Data:
    return {
        "trace": str(run.trace),
        "agent": run.agent_id,
        "status": run.status,
        "checkpoint": run.checkpoint,
        "waiting": run.waiting,
        "feedback": run.feedback,
        "calls": run.calls,
        "inputs": run.inputs,
        "outputs": run.outputs,
        "usd": str(run.usd) if run.priced else None,
        "known_usd": str(run.usd) if run.priced or run.calls > run.unpriced_count else None,
        "unpriced_count": run.unpriced_count,
        "remaining_calls": max(0, policy.max_calls - run.calls),
        "remaining_tokens": max(0, policy.max_tokens - run.inputs - run.outputs),
    }


@transaction.atomic
def exchange(secret: str, trace: UUID, message: Start | Message | None) -> Data:
    """Bind the request to the authenticated agent. Recheck rotation under lock."""
    token = digest(secret)
    link = Connection.objects.select_related("agent__company").get(digest=token)
    agent = runnable_agent(link.agent.company, link.agent_id)
    link = Connection.objects.select_for_update().get(agent=agent, digest=token)
    policy = Policy.model_validate_json(json.dumps(link.policy))
    runs = Run.objects.select_for_update().filter(company=agent.company, agent=agent)
    reply = {}
    if isinstance(message, Start):
        context = message.model_dump()
        run, created = runs.get_or_create(
            trace=trace, company=agent.company, agent=agent, defaults={"context": context}
        )
        if created:
            _log(run, "started", context)
        elif run.context != context:
            raise Conflict
    else:
        run = runs.get(trace=trace)
        if message is not None:
            reply = _apply(run, policy, message, link)
    return _summary(run, policy) | reply


def _apply(run: Run, policy: Policy, event: Message, link: Connection) -> Data:
    # An idempotency key is bound to the entire request, even the discarded arguments.
    data = event.model_dump(mode="json", exclude_none=True)
    fingerprint = salted_hmac(
        "runtime", json.dumps(data, sort_keys=True), algorithm="sha256"
    ).hexdigest()
    previous = history(run).filter(changes__key=event.key).first()
    if previous:
        if previous.changes["fingerprint"] != fingerprint:
            raise Conflict
        if isinstance(event, Read) and previous.changes["decision"] == "allow":
            if run.status != "running" or policy.check(event.tool, event.arguments) != "allow":
                raise Conflict
            if run.checkpoint != event.key:
                raise Conflict
        return _reply(previous.changes, replayed=True)
    if run.status != "running":
        raise Conflict

    decision = "recorded"
    if isinstance(event, Read):
        data.pop("arguments")
        decision = policy.check(event.tool, event.arguments)
        if decision == "allow":
            data["fields"] = sorted(event.arguments)
    elif isinstance(event, Usage):
        _charge(run, event, data, link)
    elif isinstance(event, CreateTicket):
        decision = _ticket_request(run, policy, event)
    elif event.kind == "blocked":
        run.waiting = data.copy()
        run.status = "waiting"
        decision = "review"
    elif event.kind == "finish":
        run.status = "succeeded" if event.code == "ok" else "failed"

    exhausted = run.calls >= policy.max_calls or run.inputs + run.outputs >= policy.max_tokens
    requesting_model = (
        isinstance(event, Progress) and event.kind == "decision" and event.code == "request_model"
    )
    if (
        (requesting_model and exhausted)
        or run.calls > policy.max_calls
        or run.inputs + run.outputs > policy.max_tokens
    ):
        run.status = "stopped"
        run.waiting = {}
        decision = "budget_exceeded"
    run.checkpoint = event.key
    run.save()
    data.update(decision=decision, fingerprint=fingerprint)
    _log(run, event.kind, data)
    return _reply(data, replayed=False)


def _reply(data: Data, *, replayed: bool) -> Data:
    reply = {"decision": data["decision"], "replayed": replayed}
    if "pricing_status" in data:
        reply["pricing_status"] = data["pricing_status"]
    return reply


def _charge(run: Run, event: Usage, data: Data, link: Connection) -> None:
    # Legacy reports have no call timestamp. Use the server clock once, after replay checks.
    at = timezone.now()
    provider = event.provider or link.default_provider
    price = price_for(run, provider, event.model, at)
    amount = None
    if price and price.ignored_fields:
        data["service_tier"] = link.service_tier
    if price and (not price.ignored_fields or link.service_tier == Connection.ServiceTier.STANDARD):
        if price.needs_free_confirmation:
            if price.confirmed_free_for.filter(pk=run.company_id).exists():
                amount = Decimal(0)
        else:
            amount = calculate_cost(
                uncached_input=event.inputs,
                output=event.outputs,
                input_price=price.input_price,
                output_price=price.output_price,
                cache_read_price=price.cache_read_price,
                cache_write_price=price.cache_write_price,
            )
    usage = UsageEvent.objects.create(
        run=run,
        company_id=run.company_id,
        key=event.key,
        provider=provider,
        model=event.model,
        inputs=event.inputs,
        outputs=event.outputs,
        occurred_at=at,
        price=price,
        usd=amount,
        pricing_status="unpriced" if amount is None else "priced",
    )
    data.update(pricing_status=usage.pricing_status, price_id=usage.price_id)
    if provider:
        data["provider"] = provider
    run.inputs += event.inputs
    run.outputs += event.outputs
    run.calls += 1
    if amount is None:
        run.priced = False
        run.unpriced_count += 1
        return
    run.usd += amount
    data["usd"] = str(amount)


def _ticket_request(run: Run, policy: Policy, event: CreateTicket) -> str:
    if not policy.tickets:
        return "not_allowed"
    old = Ticket.objects.filter(agent=run.agent, reference=event.reference).first()
    if old:
        if old.category != event.category:
            raise Conflict
        return "already_created"
    run.waiting = event.model_dump(mode="json")
    run.status = "waiting"
    return "review"


@transaction.atomic
def respond(run: Run, user: User, key: str, choice: str, note: str) -> None:
    """Bind a human response to exactly the pending step displayed in the form."""
    _admin(user, run.agent)
    if choice != "stop":
        runnable_agent(run.company, run.agent_id)
    run = Run.objects.select_for_update().get(pk=run.pk, company=user.company)
    if run.status != "waiting" or key != run.checkpoint or len(note) > 300:
        raise Conflict
    pending = run.waiting
    ticket = pending["kind"] == "create_ticket"
    options = ("approve", "stop") if ticket else ("retry", "alternate", "stop")
    if choice not in options:
        raise Conflict
    reply: Data = {"choice": choice, "note": note}
    if choice == "approve":
        link = Connection.objects.select_for_update().get(agent=run.agent)
        if not link.digest or not link.policy.get("tickets"):
            raise Conflict
        item, created = Ticket.objects.get_or_create(
            agent=run.agent,
            reference=pending["reference"],
            defaults={"run": run, "category": pending["category"]},
        )
        if item.category != pending["category"]:
            raise Conflict
        reply.update(ticket=item.pk, created=created)
    run.feedback[key] = reply
    run.waiting = {}
    run.status = "stopped" if choice == "stop" else "running"
    run.save()
    _log(run, "human response", {"for": key, **reply}, user)
