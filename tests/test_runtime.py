"""Run through the same JSON boundary as a customer connector."""

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import close_old_connections, connections
from django.test import Client
from pydantic import ValidationError

from accounts.models import User
from agents.models import Agent, Status
from agents.services import set_status
from audit.models import AuditEntry
from runtime.models import Connection, ModelPrice, Run, Ticket
from runtime.schema import Policy
from runtime.services import Conflict, configure, history, respond

META = {"goal": "research", "environment": "test", "version": "v1"}
RULES = {
    "reads": {
        "search": {
            "query": {"type": "string"},
            "year": {"type": "integer", "required": False, "minimum": 1999},
        }
    },
    "tickets": True,
    "max_calls": 1,
}


def call(
    client: Client, path: str, verb: str, data: dict[str, Any], status: int = 200
) -> dict[str, Any]:
    """Exercise a real request including bearer authentication and JSON validation."""
    result = client.generic(verb, path, data=json.dumps(data), content_type="application/json")
    assert result.status_code == status, result.content[:300]
    return dict(result.json())


@pytest.fixture
def path(client: Client, admin: User, agent: Agent) -> str:
    """Provision a single scoped connector and start one run."""
    ModelPrice.objects.create(
        company=agent.company,
        provider="test",
        model="mock",
        input_price="1.5",
        output_price="3",
        source="admin",
    )
    configure(
        agent,
        admin,
        "policy",
        Policy.model_validate_json(json.dumps(RULES)),
        default_provider="test",
    )
    token = configure(agent, admin, "rotate")
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer " + token
    url = f"/api/v1/runs/{uuid4()}/"
    assert call(client, url, "PUT", META)["status"] == "running"
    return url


def test_scope_and_revocation(
    client: Client, path: str, admin: User, agent: Agent, other_agent: Agent, other_admin: User
) -> None:
    assert call(client, path, "PUT", META)["calls"] == 0
    call(client, path, "PUT", META | {"goal": "different"}, 409)
    call(client, path, "PUT", META | {"company": agent.company_id}, 400)
    assert Run.objects.count() == 1
    assert client.get(path, HTTP_AUTHORIZATION="").status_code == 401
    set_status(agent, Status.PAUSED, admin)
    call(client, path, "GET", {}, 403)
    set_status(agent, Status.ACTIVE, admin)
    configure(agent, admin, "rotate")
    call(client, path, "GET", {}, 401)
    client.defaults["HTTP_AUTHORIZATION"] = "Bearer " + configure(
        other_agent, other_admin, "rotate"
    )
    call(client, path, "GET", {}, 404)
    call(client, path, "PUT", META)
    assert Run.objects.count() == 2
    configure(other_agent, other_admin, "revoke")
    call(client, path, "GET", {}, 401)
    with pytest.raises(PermissionDenied):
        configure(agent, other_admin, "rotate")


def test_tool_contract_and_replay(client: Client, path: str) -> None:
    event = {"key": "t1", "kind": "read", "tool": "search", "arguments": {"query": "private"}}
    assert call(client, path, "POST", event)["decision"] == "allow"
    assert call(client, path, "POST", event)["replayed"]
    call(client, path, "POST", event | {"tool": "update"}, 409)
    for i, (args, reason) in enumerate(
        [
            ({"query": "x", "year": True}, "invalid.year"),
            ({}, "missing.query"),
            ({"query": "", "year": 2020}, "invalid.query"),
            ({"query": "x", "year": 1900}, "invalid.year"),
            ({"query": "x", "sql": "secret"}, "unexpected_field"),
        ]
    ):
        message = event | {"key": f"bad{i}", "arguments": args}
        assert call(client, path, "POST", message)["decision"] == reason
    unknown = event | {"tool": "write", "key": "t2"}
    assert call(client, path, "POST", unknown)["decision"] == "not_allowed"
    call(client, path, "POST", event, 409)
    assert "private" not in str(list(history(Run.objects.get()).values("changes")))


def test_cost_and_budget(client: Client, path: str) -> None:
    msg = dict(kind="usage", key="u", model="mock", inputs=200, outputs=100, ms=35)
    call(client, path, "POST", msg | {"inputs": -1}, 400)
    call(client, path, "POST", msg | {"outputs": "100"}, 400)
    call(client, path, "POST", msg)
    result = call(client, path, "POST", msg)
    assert result["calls"] == 1 and result["inputs"] == 200 and result["outputs"] == 100
    assert result["usd"] == "0.000600000000"
    result = call(client, path, "POST", dict(key="m2", kind="decision", code="request_model"))
    assert result["decision"] == "budget_exceeded" and result["status"] == "stopped"
    call(client, path, "POST", dict(key="end", kind="finish", code="ok"), 409)


def test_unknown_price_and_finish(client: Client, path: str) -> None:
    call(
        client,
        path,
        "POST",
        dict(key="u", kind="usage", model="unpriced", inputs=5, outputs=1, ms=3),
    )
    end = dict(key="end", kind="finish", code="ok")
    assert call(client, path, "POST", end)["status"] == "succeeded"
    assert call(client, path, "POST", end)["usd"] is None


def test_inbox_and_feedback(
    client: Client, path: str, admin: User, other_admin: User, approver: User
) -> None:
    blocked = dict(kind="blocked", code="http_403", key="t1", tool="search")
    assert call(client, path, "POST", blocked)["status"] == "waiting"
    call(client, path, "POST", dict(kind="finish", key="end", code="ok"), 409)
    page = f"/runs/{Run.objects.get().pk}/"
    assert client.get(page).status_code == 302
    client.force_login(other_admin)
    assert client.get(page).status_code == 404
    reply = dict(step="t1", choice="alternate", note="Use public filings")
    assert client.post(page, reply).status_code == 404
    client.force_login(approver)
    assert client.get(page).status_code == 403
    client.force_login(admin)
    assert b"http_403" in client.get("/runs/?waiting=1").content
    assert b"http_403" in client.get("/runs/", {"q": str(Run.objects.get().trace)}).content
    assert b"http_403" not in client.get("/runs/?q=invalid").content
    assert b"search" in client.get(page).content
    assert b"search" in client.get(page).content
    assert client.post(page, reply | {"choice": "approve"}).status_code == 409
    assert client.post(page, reply).status_code == 302
    assert client.post(page, reply).status_code == 409
    assert b"Use public filings" in client.get(page).content
    result = call(client, path, "GET", {})
    assert result["feedback"]["t1"]["choice"] == "alternate"
    assert result["status"] == "running"


def test_connection_page(client: Client, admin: User, agent: Agent) -> None:
    page = f"/agents/{agent.pk}/connection/"
    client.force_login(admin)
    assert client.get(page).status_code == 200
    assert client.post(page, {"action": "policy", "policy": "bad"}).status_code == 400
    assert client.post(page, {"action": "policy", "policy": json.dumps(RULES)}).status_code == 302
    response = client.post(page, {"action": "rotate"})
    secret = response.context["secret"]
    assert secret and secret not in client.get(page).content.decode()
    assert secret not in str(list(AuditEntry.objects.values()))
    assert secret != Connection.objects.get().digest


def test_ticket_requires_exact_human_approval(
    client: Client, path: str, admin: User, agent: Agent
) -> None:
    msg = dict(kind="create_ticket", key="write", reference=str(uuid4()), category="timeout")
    call(client, path, "POST", msg)
    assert call(client, path, "POST", msg)["replayed"]
    assert not Ticket.objects.exists()
    run = Run.objects.get()
    configure(agent, admin, "policy", Policy())
    with pytest.raises(Conflict):
        respond(run, admin, "write", "approve", "")
    configure(agent, admin, "policy", Policy(tickets=True))
    respond(run, admin, "write", "approve", "")
    assert call(client, path, "POST", msg | {"key": "again"})["decision"] == "already_created"
    call(client, path, "POST", msg | {"key": "different", "category": "access"}, 409)
    assert Ticket.objects.count() == 1
    assert history(run).filter(action="human response").count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_approvals(client: Client, path: str, admin: User) -> None:
    call(
        client,
        path,
        "POST",
        dict(kind="create_ticket", key="w", reference=str(uuid4()), category="access"),
    )
    run = Run.objects.get()

    def approve(_: int) -> bool:
        close_old_connections()
        try:
            respond(run, admin, "w", "approve", "")
            return True
        except Conflict:
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(approve, range(2))) == 1
    assert Ticket.objects.count() == 1


def test_constraints() -> None:
    for rule in [
        {"type": "integer", "minimum": 5, "maximum": 4},
        {"type": "string", "minimum": 0},
        {"type": "integer", "enum": ["a"]},
    ]:
        with pytest.raises(ValidationError):
            Policy.model_validate({"reads": {"tool": {"x": rule}}})
    years = {"from_year": {"type": "integer"}, "to_year": {"type": "integer"}}
    contract = Policy.model_validate({"reads": {"compare_filings": years}})
    assert contract.check("compare_filings", dict(from_year=2022, to_year=2021)) == "year_order"
    assert contract.check("compare_filings", dict(from_year=2022, to_year=2022)) == "same_period"
    assert contract.check("compare_filings", dict(from_year=2022, to_year=9999)) == "invalid_period"


def test_credentials_cannot_follow_an_agent_to_another_tenant(
    agent: Agent, other_agent: Agent
) -> None:
    agent.company = other_agent.company
    with pytest.raises(DjangoValidationError):
        agent.save()
