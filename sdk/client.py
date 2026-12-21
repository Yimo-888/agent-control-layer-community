"""Synchronous Python client for one trace. Uses only the standard library."""

import json
import time
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID


class ControlError(Exception):
    """Stop the caller when authorization or recording is unavailable."""


class Control:
    """Reuse the same trace ID and stable event keys after a process restart."""

    def __init__(self, url: str, token: str, trace: UUID) -> None:
        """Use a trusted origin supplied by the host application."""
        origin = urlsplit(url)
        if (
            not origin.hostname
            or origin.username is not None
            or origin.path not in {"", "/"}
            or origin.query
            or origin.fragment
        ):
            raise ValueError("Expected an origin without credentials, path or query")
        local = origin.hostname in {"localhost", "127.0.0.1", "::1"}
        if origin.scheme != "https" and not (origin.scheme == "http" and local):
            raise ValueError("HTTPS required outside localhost")
        self.origin = origin
        self.path = f"/api/v1/runs/{UUID(str(trace))}/"
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def _send(self, method: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps(data, allow_nan=False).encode() if data is not None else None
        transport = HTTPSConnection if self.origin.scheme == "https" else HTTPConnection
        for attempt in range(3):
            conn = transport(self.origin.netloc, timeout=10)
            try:
                conn.request(method, self.path, body, self.headers)
                response = conn.getresponse()
                if response.status == 200:
                    result = json.loads(response.read())
                    if not isinstance(result, dict):
                        raise ControlError("Invalid control response")
                    return result
                if response.status not in (408, 429, 500, 502, 503, 504):
                    raise ControlError(f"Control returned HTTP {response.status}")
            except (TimeoutError, ConnectionError, HTTPException):
                pass
            except (OSError, ValueError) as exc:
                raise ControlError("Transport or response validation failed") from exc
            finally:
                conn.close()
            if attempt < 2:
                time.sleep(2**attempt)
        raise ControlError("Control unavailable. Resume with the same trace.")

    def start(self, goal: str, version: str, environment: str) -> dict[str, Any]:
        """Create or reopen a trace with identical context."""
        return self._send("PUT", {"goal": goal, "version": version, "environment": environment})

    def status(self) -> dict[str, Any]:
        """Fetch the durable cursor, feedback, budgets and status."""
        return self._send("GET")

    def event(self, key: str, kind: str, **fields: Any) -> dict[str, Any]:
        """Record one logical step. Keep the full payload stable across retries."""
        return self._send("POST", dict(key=key, kind=kind, **fields))

    def authorize(self, key: str, tool: str, arguments: dict[str, Any]) -> bool:
        """Dispatch a registered read only if this returns True."""
        result = self.event(key, "read", tool=tool, arguments=arguments)
        return result.get("status") == "running" and result.get("decision") == "allow"
