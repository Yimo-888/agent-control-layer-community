"""Synthetic provider responses for the standalone SDK and the actual B1 HTTP endpoint."""

import json
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from django.test import Client
from pytest_django.live_server_helper import LiveServer

from accounts.models import User
from agents.models import Agent
from runtime.models import UsageEvent
from runtime.services import configure, history
from sdk.client import Control
from sdk.usage import (
    AnthropicMessagesStream,
    OpenAIChatStream,
    OpenAIResponsesStream,
    anthropic_messages,
    openai_chat_completions,
    openai_responses,
)
from tests.test_context_pricing import ASTRA, CLAUDE, load
from tests.test_pricing import rate
from tests.test_runtime import call
from tests.test_usage import start

CALL: dict[str, Any] = dict(key="u1", request_model="requested", ms=153)
AT = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
SENSITIVE = "private-synthetic-data"
OPENAI = {
    "id": "resp_body",
    "model": "astra",
    "service_tier": "default",
    "created_at": AT.timestamp(),
    "_request_id": "header_request",
    "input": SENSITIVE,
    "output": [SENSITIVE],
    "api_key": SENSITIVE,
}
RESPONSES: dict[str, Any] = OPENAI | {
    "usage": {
        "input_tokens": 1000,
        "output_tokens": 90,
        "total_tokens": 1090,
        "input_tokens_details": {
            "cached_tokens": 100,
            "cache_write_tokens": 50,
            "cache_write_tokens_details": {"ttl_30m_tokens": 20, "ttl_12h_tokens": 30},
        },
        "output_tokens_details": {"reasoning_tokens": 42},
    },
}
CHAT: dict[str, Any] = {
    "id": "chatcmpl_body",
    "model": "astra",
    "service_tier": "default",
    "created": int(AT.timestamp()),
    "_request_id": "header_request",
    "choices": [{"message": {"content": SENSITIVE}}],
    "usage": {
        "prompt_tokens": 1000,
        "completion_tokens": 90,
        "total_tokens": 1090,
        "prompt_tokens_details": {"cached_tokens": 100, "cache_write_tokens": 0},
        "completion_tokens_details": {"reasoning_tokens": 42},
    },
}
MESSAGE: dict[str, Any] = {
    "id": "msg_body",
    "model": "haiku",
    "_request_id": "header_request",
    "content": [{"text": SENSITIVE}],
    "usage": {
        "input_tokens": 850,
        "cache_read_input_tokens": 100,
        "output_tokens": 90,
        "cache_creation_input_tokens": 50,
        "cache_creation": {"ephemeral_5m_input_tokens": 20, "ephemeral_1h_input_tokens": 30},
        "service_tier": "standard",
    },
}
BUILD = {
    "responses": openai_responses,
    "chat": openai_chat_completions,
    "messages": anthropic_messages,
}
BODIES = {"responses": RESPONSES, "chat": CHAT, "messages": MESSAGE}
TOKENS = {"inputs", "uncached_input", "cache_read", "cache_write_tokens", "output"}


def as_object(data: object) -> object:
    """Supply nested SDK-style attributes, including private fields that must be ignored."""
    return json.loads(json.dumps(data), object_hook=lambda row: SimpleNamespace(**row))


@pytest.mark.parametrize("api", BODIES)
@pytest.mark.parametrize("attributes", [False, True])
def test_finished_body_and_exact_json(api: str, attributes: bool) -> None:
    body = BODIES[api]
    result = BUILD[api](as_object(body) if attributes else body, **CALL)
    expected = dict(
        **CALL,
        kind="usage",
        provider="anthropic" if api == "messages" else "openai",
        provider_request_id=body["id"],
        response_model=body["model"],
        service_tier="standard" if api == "messages" else "default",
        uncached_input=900 if api == "chat" else 850,
        cache_read=100,
        output=90,
        cache_write_tokens={
            "responses": {"30m": 20, "12h": 30},
            "chat": {},
            "messages": {"5m": 20, "1h": 30},
        }[api],
    )
    if api == "messages":
        assert datetime.fromisoformat(result["occurred_at"]).tzinfo == UTC
        expected["occurred_at"] = result["occurred_at"]
    else:
        expected["occurred_at"] = AT.isoformat()
    assert result == json.loads(json.dumps(result, allow_nan=False)) == expected


@pytest.mark.parametrize("api", BODIES)
def test_missing_usage_and_header_id_are_never_invented(api: str) -> None:
    body = {"_request_id": "header", "usage": None, "content": SENSITIVE}
    offset = AT.astimezone(timezone(timedelta(hours=-5)))
    result = BUILD[api](body, **CALL, occurred_at=offset)
    assert result == CALL | dict(
        provider="anthropic" if api == "messages" else "openai",
        kind="usage",
        occurred_at=AT.isoformat(),
    )


@pytest.mark.parametrize(
    "split", [None, {}, {"ttl_30m_tokens": 50}, {"ttl_30m_tokens": 20, "ttl_12h_tokens": 31}]
)
def test_openai_unsplit_and_disagreeing_writes(split: dict[str, int] | None) -> None:
    details = {"cached_tokens": 100, "cache_write_tokens": 50, "cache_write_tokens_details": split}
    usage = RESPONSES["usage"] | {"input_tokens_details": details}
    result = openai_responses(RESPONSES | {"usage": usage}, **CALL)
    assert result["cache_write_tokens"] == {"unknown": 50}
    assert result["uncached_input"] == 850 and result["inputs"] == 1000
    chat = CHAT["usage"] | {
        "prompt_tokens_details": {"cached_tokens": 100, "cache_write_tokens": 50}
    }
    result = openai_chat_completions({"usage": chat}, **CALL)
    assert result["cache_write_tokens"] == {"unknown": 50} and result["uncached_input"] == 850


@pytest.mark.parametrize(
    "split", [None, {"ephemeral_5m_input_tokens": 20, "ephemeral_1h_input_tokens": 29}]
)
def test_anthropic_unsplit_and_disagreeing_writes(split: dict[str, int] | None) -> None:
    result = anthropic_messages(
        {"usage": MESSAGE["usage"] | {"cache_creation": split}},
        **CALL,
    )
    assert result["cache_write_tokens"] == {"unknown": 50}
    assert result["uncached_input"] == 850


@pytest.mark.parametrize("bad", [None, -1, True, 1.0, "1", 100_000_001])
def test_invalid_counts_are_omitted(bad: object) -> None:
    usage = {
        "input_tokens": 100,
        "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": bad},
        "output_tokens": bad,
    }
    result = openai_responses({"usage": usage}, **CALL)
    assert result.keys() & TOKENS == {"inputs", "cache_read"}
    assert result["inputs"] == 100 and result["cache_read"] == 0
    msg = anthropic_messages(
        {
            "usage": {
                "cache_read_input_tokens": bad,
                "cache_creation_input_tokens": bad,
                "input_tokens": 100,
                "output_tokens": 0,
            }
        },
        **CALL,
    )
    assert msg.keys() & TOKENS == {"uncached_input", "output"}
    assert (msg["uncached_input"], msg["output"]) == (100, 0)


def test_chat_defaults_only_apply_inside_prompt_details() -> None:
    details = SimpleNamespace(
        cached_tokens=100, cache_write_tokens=0, model_fields_set={"cached_tokens"}
    )
    usage = SimpleNamespace(
        prompt_tokens=110,
        prompt_tokens_details=details,
        completion_tokens=0,
        model_fields_set={"prompt_tokens", "prompt_tokens_details"},
    )
    result = openai_chat_completions(SimpleNamespace(usage=usage), **CALL)
    assert result["cache_read"] == 100 and result["cache_write_tokens"] == {}
    assert result["uncached_input"] == 10 and "output" not in result


@pytest.mark.parametrize(
    "details,uncached,reads,writes",
    [
        ({}, 1000, 0, {}),
        ({"cached_tokens": 5}, 995, 5, {}),
        ({"cache_write_tokens": 2}, 998, 0, {"unknown": 2}),
    ],
)
def test_chat_defaults_missing_cache_counters(
    details: dict[str, int],
    uncached: int,
    reads: int,
    writes: dict[str, int],
) -> None:
    usage = CHAT["usage"] | {"prompt_tokens_details": details}
    result = openai_chat_completions({"usage": usage}, **CALL)
    assert result["uncached_input"] == uncached and result["cache_read"] == reads
    assert result["cache_write_tokens"] == writes
    assert result["output"] == 90
    response = RESPONSES["usage"] | {"input_tokens_details": details}
    partial = openai_responses({"usage": response}, **CALL)
    assert "uncached_input" not in partial and partial["inputs"] == 1000


def test_incomplete_or_contradictory_openai_details() -> None:
    for missing in (None, False, ["invalid"]):
        chat = CHAT["usage"] | {"prompt_tokens_details": missing}
        result = openai_chat_completions({"usage": chat}, **CALL)
        assert result.keys() & TOKENS == {"inputs", "output"}
    usage = RESPONSES["usage"]
    for changes in (
        {"input_tokens_details": {"cached_tokens": 980, "cache_write_tokens": 30}},
        {"input_tokens_details": None},
    ):
        report = openai_responses({"usage": usage | changes}, **CALL)
        assert report.keys() & TOKENS == {"inputs", "output"} and report["inputs"] == 1000
    result = openai_responses({"usage": usage | {"total_tokens": 1091}}, **CALL)
    assert not result.keys() & TOKENS
    bad = usage | {"output_tokens_details": {"reasoning_tokens": 91}}
    assert "output" not in openai_responses({"usage": bad}, **CALL)
    details = usage["input_tokens_details"] | {"cache_write_tokens": 0}
    result = openai_responses({"usage": usage | {"input_tokens_details": details}}, **CALL)
    assert "cache_write_tokens" not in result and "uncached_input" not in result
    assert result["inputs"] == 1000
    invalid = {"input_tokens": -1, "output_tokens": 10}
    assert "inputs" not in openai_responses({"usage": invalid}, **CALL)


@pytest.mark.parametrize("api", ["chat", "responses"])
def test_total_without_details_counts_against_budget_but_never_costs(
    api: str,
    client: Client,
    agent: Agent,
    admin: User,
) -> None:
    path = start(client, agent, admin)
    price = rate(provider="openai", model="astra")
    usage = {k: v for k, v in BODIES[api]["usage"].items() if not k.endswith("_details")}
    report = BUILD[api](BODIES[api] | {"usage": usage}, **CALL, occurred_at=datetime.now(UTC))
    assert report.keys() & TOKENS == {"inputs", "output"}
    assert report["inputs"] == 1000
    reply = call(client, path, "POST", report)
    assert reply["remaining_tokens"] == 1_000_000 - 1090
    assert reply["pricing_status"] == "unpriced" and reply["known_usd"] is None
    saved = UsageEvent.objects.get()
    assert saved.price == price and saved.usd is None and saved.inputs == 1000
    assert call(client, path, "POST", report) == reply | {"replayed": True}


def test_metadata_and_errors_are_safe(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    class Broken:
        @property
        def usage(self) -> object:
            raise RuntimeError(SENSITIVE)

    for bad in (
        Broken(),
        {"id": "sk-proj-" + SENSITIVE},
        {"service_tier": "sk-ant-" + SENSITIVE},
        {"model": "unexpected content " + SENSITIVE},
    ):
        with pytest.raises(ValueError) as exc:
            openai_responses(bad, **CALL)
        assert SENSITIVE not in str(exc.value) and exc.value.__context__ is None
    for invalid in (
        {"key": "sk-" + SENSITIVE},
        {"request_model": "sk-ant-" + SENSITIVE},
        {"ms": True},
        {"occurred_at": AT.replace(tzinfo=None)},
    ):
        with pytest.raises(ValueError) as exc:
            anthropic_messages(MESSAGE, **(CALL | invalid))
        assert SENSITIVE not in str(exc.value)
    assert capsys.readouterr() == ("", "") and not caplog.records


@pytest.mark.parametrize("kind", ["response.completed", "response.incomplete", "response.failed"])
def test_responses_stream_uses_terminal_usage_once(kind: str) -> None:
    stream = OpenAIResponsesStream()
    stream.feed({"type": "response.created", "response": RESPONSES})
    stream.feed({"type": "response.output_text.done", "text": SENSITIVE})
    assert stream.finish(**CALL) is None
    final = as_object({"type": kind, "response": RESPONSES})
    stream.feed(final)
    stream.feed(final)
    assert stream.finish(**CALL) == openai_responses(RESPONSES, **CALL)
    assert stream.finish(**CALL) is None


@pytest.mark.parametrize("kind", ["response.completed", "response.incomplete", "response.failed"])
@pytest.mark.parametrize("usage", [None, {}])
def test_responses_stream_without_usage(kind: str, usage: object) -> None:
    stream = OpenAIResponsesStream()
    stream.feed({"type": kind, "response": OPENAI | {"usage": usage}})
    result = stream.finish(**CALL)
    if kind == "response.incomplete":
        assert result == openai_responses(OPENAI, **CALL)
        assert not result.keys() & TOKENS
    else:
        assert result is None
    assert stream.finish(**CALL) is None


@pytest.mark.parametrize("kind", ["response.incomplete", "response.failed"])
def test_responses_stream_preserves_partial_usage(kind: str) -> None:
    stream = OpenAIResponsesStream()
    body = OPENAI | {"usage": {"input_tokens": 25}}
    stream.feed({"type": kind, "response": body})
    report = stream.finish(**CALL)
    assert report == openai_responses(body, **CALL)
    assert report["inputs"] == 25 and "output" not in report


def test_chat_stream_requires_final_usage_chunk() -> None:
    stream = OpenAIChatStream()
    stream.feed(as_object(CHAT | {"usage": None}))
    stream.feed({"choices": [{"finish_reason": "stop"}], "usage": {"completion_tokens": 2}})
    stream.feed({"choices": [], "usage": None})
    assert stream.finish(**CALL) is None
    stream.feed(as_object({"choices": [], "usage": CHAT["usage"]}))
    assert stream.finish(**CALL) == openai_chat_completions(CHAT, **CALL)
    assert stream.finish(**CALL) is None


START = {
    "type": "message_start",
    "message": MESSAGE | {"usage": MESSAGE["usage"] | {"output_tokens": 1}},
}
DELTA = {"type": "message_delta", "usage": {"output_tokens": 12}}
STOP = {"type": "message_stop"}


@pytest.mark.parametrize("source", ["message", "message_start", "message_delta"])
@pytest.mark.parametrize(
    "speed,geo,tier",
    [
        ("standard", "global", "standard"),
        ("fast", "global", "fast"),
        ("standard", "us", "us"),
        ("fast", "us", "fast"),
    ],
)
def test_anthropic_pricing_modifiers(
    client: Client,
    agent: Agent,
    admin: User,
    tmp_path: Path,
    source: str,
    speed: str,
    geo: str,
    tier: str,
) -> None:
    path = start(client, agent, admin)
    assert "Imported 1" in load(tmp_path, {"haiku": CLAUDE})
    modifiers = {"speed": speed, "inference_geo": geo}
    message = MESSAGE | {"usage": MESSAGE["usage"] | modifiers}
    report: dict[str, Any] | None
    if source == "message":
        report = anthropic_messages(as_object(message), **CALL)
    else:
        stream = AnthropicMessagesStream()
        stream.feed(
            {"type": "message_start", "message": message} if source == "message_start" else START
        )
        delta = {"output_tokens": 90, "service_tier": "standard"}
        if source == "message_delta":
            delta.update(modifiers)
        stream.feed(as_object({"type": "message_delta", "usage": delta}))
        stream.feed(STOP)
        report = stream.finish(**CALL)
    assert report and report["service_tier"] == tier
    reply = call(client, path, "POST", report)
    event = UsageEvent.objects.get()
    assert event.service_tier == tier and event.price is not None
    if tier == "standard":
        assert reply["pricing_status"] == "priced" and event.usd == Decimal("0.0001395")
    else:
        assert reply["pricing_status"] == "unpriced" and event.usd is None


def test_anthropic_stream_replaces_cumulative_counts() -> None:
    stream = AnthropicMessagesStream()
    stream.feed(as_object(START))
    stream.feed({"type": "content_block_delta", "delta": {"text": SENSITIVE}})
    stream.feed(DELTA)
    stream.feed(
        as_object(
            {
                "type": "message_delta",
                "usage": {
                    "output_tokens": 90,
                    "input_tokens": None,
                    "cache_creation_input_tokens": 50,
                },
            }
        )
    )
    assert stream.finish(**CALL) is None
    stream.feed(STOP)
    assert stream.finish(**CALL, occurred_at=AT) == anthropic_messages(
        MESSAGE, **CALL, occurred_at=AT
    )
    assert stream.finish(**CALL) is None


@pytest.mark.parametrize(
    "events",
    [
        [START],
        [START, STOP],
        [START, DELTA],
        [START, DELTA, {"type": "error"}, STOP],
        [START, DELTA, {"type": "message_delta", "usage": {}}, STOP],
        [START, DELTA, {"type": "message_delta", "usage": {"output_tokens": 4}}, STOP],
        [DELTA, STOP],
    ],
)
def test_incomplete_anthropic_stream(events: list[object]) -> None:
    stream = AnthropicMessagesStream()
    for event in events:
        stream.feed(event)
    assert stream.finish(**CALL) is None


def test_anthropic_final_usage_replaces_stale_split() -> None:
    stream = AnthropicMessagesStream()
    stream.feed(START)
    stream.feed(
        {
            "type": "message_delta",
            "usage": {
                "input_tokens": 900,
                "cache_creation_input_tokens": 75,
                "cache_read_input_tokens": 105,
                "output_tokens": 92,
                "service_tier": "priority",
            },
        }
    )
    stream.feed(STOP)
    report = stream.finish(**CALL)
    assert report and report["cache_write_tokens"] == {"unknown": 75}
    assert report["service_tier"] == "priority"
    assert (report["uncached_input"], report["cache_read"], report["output"]) == (900, 105, 92)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize(
    "api,cost",
    [
        ("responses", "0.01124"),
        ("chat", "0.01084"),
        ("messages", "0.0001395"),
    ],
)
def test_saved_report_price_and_replay(
    api: str,
    streaming: bool,
    cost: str,
    live_server: LiveServer,
    agent: Agent,
    admin: User,
    tmp_path: Path,
) -> None:
    assert "Imported 2" in load(tmp_path, {"astra": ASTRA, "haiku": CLAUDE})
    control = Control(live_server.url, configure(agent, admin, "rotate"), uuid4())
    control.start("lookup", "v1", "test")
    at = datetime.now(UTC)
    if streaming:
        collector: OpenAIResponsesStream | OpenAIChatStream | AnthropicMessagesStream
        if api == "responses":
            collector = OpenAIResponsesStream()
            collector.feed({"type": "response.completed", "response": RESPONSES})
        elif api == "chat":
            collector = OpenAIChatStream()
            collector.feed(CHAT | {"choices": []})
        else:
            collector = AnthropicMessagesStream()
            collector.feed(START)
            collector.feed(DELTA)
            collector.feed({"type": "message_delta", "usage": {"output_tokens": 90}})
            collector.feed(STOP)
        report = collector.finish(**CALL, occurred_at=at)
        assert report
    else:
        report = BUILD[api](BODIES[api], **CALL, occurred_at=at)
    saved = tmp_path / "event.json"
    saved.write_text(json.dumps(report, allow_nan=False))
    first = control.event(**report)
    assert first["pricing_status"] == "priced" and Decimal(first["usd"]) == Decimal(cost)
    assert not first["replayed"] and first["calls"] == 1
    assert control.event(**json.loads(saved.read_text())) == first | {"replayed": True}
    event = UsageEvent.objects.get()
    assert event.occurred_at == at and event.usd == Decimal(cost)
    assert event.provider_request_id == BODIES[api]["id"]
    assert (event.inputs, event.outputs) == (1000, 90)
    audit = history(event.run).get(action="usage")
    assert audit.changes["ms"] == CALL["ms"] and SENSITIVE not in json.dumps(audit.changes)
