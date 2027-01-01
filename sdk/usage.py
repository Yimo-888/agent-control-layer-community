"""Build replayable usage events from provider metadata and token counts only."""

import re
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, NotRequired, TypedDict, Unpack

_MAX_COUNT = 100_000_000
_LABEL = re.compile(r"[a-zA-Z0-9_.-]{1,80}")
_IDENTIFIER = re.compile(r"[a-zA-Z0-9_.:/-]{1,255}")


class _Call(TypedDict):
    key: str
    request_model: str
    ms: int
    occurred_at: NotRequired[datetime]


def _get(obj: object, name: str, default: object = None) -> object:
    # Never serialize an SDK object or expose errors raised by its accessors.
    with suppress(Exception):
        if isinstance(obj, dict):
            return obj.get(name, default)
        # SDK models can expose a default for a field absent from the response.
        supplied = getattr(obj, "model_fields_set", None)
        if isinstance(supplied, (set, frozenset)) and name not in supplied:
            return default
        return getattr(obj, name, default)
    raise ValueError("Cannot read provider usage metadata")


def _identifier(value: object, pattern: re.Pattern[str] = _IDENTIFIER) -> str:
    if (
        type(value) is not str
        or not pattern.fullmatch(value)
        or re.search(r"(^|[/:.])sk-", value, re.IGNORECASE)
    ):
        raise ValueError("Invalid usage identifier")
    return value


def _count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= _MAX_COUNT else None


def _metadata(response: object, provider: str, tier: object, created: object) -> dict[str, Any]:
    fields: dict[str, Any] = {"provider": provider}
    for source, target in (("id", "provider_request_id"), ("model", "response_model")):
        value = _get(response, source)
        if value is not None:
            fields[target] = _identifier(value)
    if tier is not None:
        fields["service_tier"] = _identifier(tier, _LABEL)
    if isinstance(created, (int, float)) and not isinstance(created, bool):
        with suppress(OverflowError, ValueError, OSError):
            fields["occurred_at"] = datetime.fromtimestamp(created, UTC).isoformat()
    return fields


def _report(fields: dict[str, Any], call: _Call) -> dict[str, Any]:
    if _count(call["ms"]) is None:
        raise ValueError("Invalid usage duration")
    at = call.get("occurred_at")
    if at is not None:
        if not isinstance(at, datetime) or at.utcoffset() is None:
            raise ValueError("Expected an aware timestamp")
        fields["occurred_at"] = at.astimezone(UTC).isoformat()
    elif "occurred_at" not in fields:
        fields["occurred_at"] = datetime.now(UTC).isoformat()
    return dict(
        kind="usage",
        key=_identifier(call["key"], _LABEL),
        request_model=_identifier(call["request_model"]),
        ms=call["ms"],
        **fields,
    )


_OPENAI_SPLIT = {"30m": "ttl_30m_tokens", "12h": "ttl_12h_tokens"}
_ANTHROPIC_SPLIT = {"5m": "ephemeral_5m_input_tokens", "1h": "ephemeral_1h_input_tokens"}


def _writes(total: int | None, split: object, names: dict[str, str]) -> dict[str, int] | None:
    if total is None:
        return None
    if split is None:
        return {"unknown": total} if total else {}
    writes = {}
    for ttl, name in names.items():
        count = _count(_get(split, name))
        if count is None:
            return {"unknown": total} if total else None
        writes[ttl] = count
    if sum(writes.values()) != total:
        return {"unknown": total} if total else None
    return writes if total else {}


def _openai(response: object, *, chat: bool) -> dict[str, Any]:
    fields = _metadata(
        response,
        "openai",
        _get(response, "service_tier"),
        _get(response, "created" if chat else "created_at"),
    )
    usage = _get(response, "usage")
    input_name, output_name = (
        ("prompt_tokens", "completion_tokens") if chat else ("input_tokens", "output_tokens")
    )
    inputs = _count(_get(usage, input_name))
    output = _count(_get(usage, output_name))
    total = _get(usage, "total_tokens")
    if (
        total is not None
        and inputs is not None
        and output is not None
        and (type(total) is not int or total != inputs + output)
    ):
        return fields
    reasoning = _get(_get(usage, output_name + "_details"), "reasoning_tokens")
    if output is not None and (
        reasoning is None or (type(reasoning) is int and 0 <= reasoning <= output)
    ):
        fields["output"] = output

    details = _get(usage, input_name + "_details")
    # Only Chat defines defaults for omitted counters inside a supplied object.
    if isinstance(details, (str, int, float, list)):
        details = None
    default = 0 if chat and details is not None else None
    reads = _count(_get(details, "cached_tokens", default))
    written = _count(_get(details, "cache_write_tokens", default))
    split = None if chat else _get(details, "cache_write_tokens_details")
    writes = _writes(written, split, _OPENAI_SPLIT)
    cached = (reads or 0) + (written or 0)
    if inputs is not None and (
        reads is None or writes is None or "unknown" in writes or cached > inputs
    ):
        # Keep the total for limits even when it cannot be priced.
        fields["inputs"] = inputs
    if cached > (inputs if inputs is not None else _MAX_COUNT):
        return fields
    if reads is not None:
        fields["cache_read"] = reads
    if writes is not None:
        fields["cache_write_tokens"] = writes
    if inputs is not None and reads is not None and writes is not None:
        fields["uncached_input"] = inputs - cached
    return fields


def _anthropic_usage(fields: dict[str, Any], usage: object) -> None:
    # Deltas can repeat input counters or omit them. Output is always a snapshot.
    fields.pop("output", None)
    for name, target in (
        ("input_tokens", "uncached_input"),
        ("cache_read_input_tokens", "cache_read"),
        ("output_tokens", "output"),
    ):
        value = _get(usage, name)
        if value is not None:
            fields.pop(target, None)
            if (count := _count(value)) is not None:
                fields[target] = count
    tier = _get(usage, "service_tier")
    # Later deltas can repeat the standard tier without the pricing modifiers.
    previous_tier = fields.get("service_tier")
    if _get(usage, "speed") == "fast" or previous_tier == "fast":
        fields["service_tier"] = "fast"
    elif _get(usage, "inference_geo") == "us" or previous_tier == "us":
        fields["service_tier"] = "us"
    elif tier is not None:
        fields["service_tier"] = _identifier(tier, _LABEL)
    creation = _get(usage, "cache_creation_input_tokens")
    if creation is not None:
        total = _count(creation)
        split = _get(usage, "cache_creation")
        previous = fields.get("cache_write_tokens")
        if split is not None or previous is None or sum(previous.values()) != total:
            fields.pop("cache_write_tokens", None)
            if (writes := _writes(total, split, _ANTHROPIC_SPLIT)) is not None:
                fields["cache_write_tokens"] = writes
    inputs = fields.get("uncached_input", 0) + fields.get("cache_read", 0)
    if inputs + sum(fields.get("cache_write_tokens", {}).values()) > _MAX_COUNT:
        for target in ("uncached_input", "cache_read", "cache_write_tokens"):
            fields.pop(target, None)


def openai_responses(response: object, **call: Unpack[_Call]) -> dict[str, Any]:
    """Build one event from a finished Responses API response."""
    return _report(_openai(response, chat=False), call)


def openai_chat_completions(response: object, **call: Unpack[_Call]) -> dict[str, Any]:
    """Build one event from a finished Chat Completion."""
    return _report(_openai(response, chat=True), call)


def anthropic_messages(message: object, **call: Unpack[_Call]) -> dict[str, Any]:
    """Build one event from a finished Anthropic Message."""
    fields = _metadata(message, "anthropic", None, None)
    _anthropic_usage(fields, _get(message, "usage"))
    return _report(fields, call)


class _Stream:
    def __init__(self) -> None:
        self._fields: dict[str, Any] = {}
        self._done = False
        self._finished = False
        self._allow_partial = False

    def finish(self, **call: Unpack[_Call]) -> dict[str, Any] | None:
        """Return at most one report. Call once after the event loop exits normally."""
        if self._finished or not self._done:
            return None
        if not self._allow_partial and "output" not in self._fields:
            return None
        event = _report(self._fields, call)
        self._finished = True
        return event


class OpenAIResponsesStream(_Stream):
    """Collect the first terminal event for one Responses call."""

    def feed(self, event: object) -> None:
        """Observe a raw Responses event without retaining its output."""
        if self._done:
            return
        kind = _get(event, "type")
        if kind not in ("response.completed", "response.incomplete", "response.failed"):
            return
        self._done = True
        response = _get(event, "response")
        if kind == "response.failed" and not _get(response, "usage"):
            return
        self._allow_partial = kind != "response.completed"
        self._fields = _openai(response, chat=False)


class OpenAIChatStream(_Stream):
    """Collect the final empty-choices chunk with stream_options.include_usage."""

    def feed(self, chunk: object) -> None:
        """Observe a raw Chat Completion chunk."""
        if self._done:
            return
        if _get(chunk, "choices") == [] and _get(chunk, "usage") is not None:
            self._fields.update(_openai(chunk, chat=True))
            self._done = True
        else:
            self._fields.update(
                _metadata(chunk, "openai", _get(chunk, "service_tier"), _get(chunk, "created"))
            )


class AnthropicMessagesStream(_Stream):
    """Collect message_start input and the final cumulative message_delta usage."""

    def feed(self, event: object) -> None:
        """Observe raw Messages events through message_stop."""
        if self._done:
            return
        kind = _get(event, "type")
        if kind == "message_start":
            message = _get(event, "message")
            self._fields = _metadata(message, "anthropic", None, None)
            _anthropic_usage(self._fields, _get(message, "usage"))
            self._fields.pop("output", None)
        elif kind == "message_delta" and self._fields:
            previous = self._fields.get("output")
            _anthropic_usage(self._fields, _get(event, "usage"))
            if previous is not None and self._fields.get("output", previous) < previous:
                self._fields.pop("output")
        elif kind == "message_stop":
            self._done = True
        elif kind == "error":
            self._fields.clear()
