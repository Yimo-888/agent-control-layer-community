"""Exercise the standalone client against Django over HTTP."""

import subprocess
import sys
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.test import Client
from pytest_django.live_server_helper import LiveServer

from accounts.models import User
from examples.demo import provision
from runtime.models import Run
from runtime.services import history
from sdk.client import Control, ControlError


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("choice", "source"), [("alternate", "archive"), ("retry", "catalog"), ("stop", "")]
)
def test_two_processes(live_server: LiveServer, client: Client, choice: str, source: str) -> None:
    username, _, token = provision()
    trace = uuid4()

    def agent() -> str:
        return subprocess.check_output(  # noqa: S603
            [sys.executable, "-m", "examples.agent", str(trace)],
            env={"CONTROL_URL": live_server.url, "CONTROL_TOKEN": token},
            text=True,
            timeout=15,
        ).strip()

    assert agent() == "waiting"
    run = Run.objects.get(trace=trace)
    assert run.waiting["code"] == "http_403"
    client.force_login(User.objects.get(username=username))
    assert client.post(f"/runs/{run.pk}/", {"step": "issue", "choice": choice}).status_code == 302
    assert agent() == ("succeeded" if source else "stopped")
    state = Control(live_server.url, token, trace).status()
    assert state["calls"] == 1 and state["inputs"] + state["outputs"] == 250
    assert state["usd"] == "0.000400000000"
    tools = history(run).filter(action="read").values_list("changes__tool", flat=True)
    assert list(tools) == (["catalog", source] if source else ["catalog"])


@pytest.mark.parametrize("url", ["http://example.org", "https://key@example.org", "https://x/?k"])
def test_reject_unsafe_origin(url: str) -> None:
    with pytest.raises(ValueError):
        Control(url, "unused", uuid4())


@patch("sdk.client.time.sleep")
def test_bounded_timeout(sleep: object) -> None:
    with (
        patch("sdk.client.HTTPSConnection.request", side_effect=TimeoutError) as request,
        pytest.raises(ControlError),
    ):
        Control("https://example.org", "unused", uuid4()).authorize("a", "catalog", {})
    assert request.call_count == 3
    assert request.call_args_list == [request.call_args] * 3


@pytest.mark.parametrize("code", [302, 401, 403, 409])
def test_do_not_redirect_or_retry_a_denial(code: int) -> None:
    with patch("sdk.client.HTTPSConnection") as conn:
        conn.return_value.getresponse.return_value.status = code
        with pytest.raises(ControlError, match=str(code)):
            Control("https://example.org", "unused", uuid4()).status()
        assert conn.call_count == 1


@pytest.mark.parametrize("body", [b"not-json", b"[]"])
def test_invalid_replies_never_authorize(body: bytes) -> None:
    with patch("sdk.client.HTTPSConnection") as conn:
        response = conn.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = body
        with pytest.raises(ControlError):
            Control("https://example.org", "unused", uuid4()).authorize("a", "catalog", {})
