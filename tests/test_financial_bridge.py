"""Exercise an opt-in Financial Research Agent checkout over the real HTTP API."""

import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from django.test import Client
from pytest_django.live_server_helper import LiveServer

from accounts.models import User
from agents.models import Agent
from runtime.models import Run
from runtime.schema import Policy
from runtime.services import configure, history

pytestmark = [
    pytest.mark.skipif(
        not os.getenv("FINAGENT_ROOT"), reason="Set FINAGENT_ROOT to a local checkout"
    ),
    pytest.mark.django_db(transaction=True),
]


@pytest.mark.parametrize("choice", ["alternate", "retry", "stop"])
def test_financial_review_across_processes(
    live_server: LiveServer,
    client: Client,
    admin: User,
    agent: Agent,
    tmp_path: Path,
    choice: str,
) -> None:
    root = Path(os.environ["FINAGENT_ROOT"]).resolve()
    python = os.environ.get("FINAGENT_PYTHON", str(root / "venv/bin/python"))
    trace = uuid4()
    # Keep the agent's normal credentials, provider settings and checkpoints out of this test.
    env = {
        "PYTHON_DOTENV_DISABLED": "1",
        "NO_PROXY": "localhost,127.0.0.1,::1",
        "CONTROL_URL": live_server.url,
        "CONTROL_STATE_DIR": str(tmp_path / "state"),
    }

    def invoke(*args: str) -> str:
        return subprocess.check_output(  # noqa: S603
            [python, "-B", "-m", *args],
            cwd=root,
            env=env,
            text=True,
            timeout=20,
            stderr=subprocess.PIPE,
        ).strip()

    policy = Policy.model_validate_json(invoke("finagent.managed", "--policy"))
    configure(agent, admin, "policy", policy)
    env["CONTROL_TOKEN"] = configure(agent, admin, "rotate")
    demo = ("evals.connector_demo", str(trace))
    assert invoke(*demo) == "waiting"
    run = Run.objects.get(agent=agent, trace=trace)
    assert run.status == "waiting" and run.waiting["code"] == "http_403"
    assert run.waiting["tool"] == "lookup_company" and run.calls == 1

    if choice == "retry":
        # A reviewer may request a retry, but cannot override a tightened tool policy.
        del policy.reads["lookup_company"]
        configure(agent, admin, "policy", policy)
    client.force_login(admin)
    review = client.post(f"/runs/{run.pk}/", {"step": run.checkpoint, "choice": choice})
    assert review.status_code == 302
    events = history(run)
    assert events.filter(action="human response", actor=admin).count() == 1
    if choice == "stop":
        count = events.count()
        with pytest.raises(subprocess.CalledProcessError) as exc:
            invoke(*demo, "--resume")
        assert "stopped" in exc.value.stderr
        run.refresh_from_db()
        assert run.status == "stopped" and events.count() == count
        return

    assert invoke(*demo, "--resume") == "ok"
    run.refresh_from_db()
    assert run.status == "succeeded" and not run.waiting
    assert (run.calls, run.inputs, run.outputs) == (3, 36, 15)
    reads = events.filter(action="read").values_list("changes__tool", "changes__decision")
    expected = [("lookup_company", "allow"), ("get_financials", "allow")]
    if choice == "retry":
        expected.insert(1, ("lookup_company", "not_allowed"))
    assert list(reads) == expected
    audit = json.dumps(list(events.values_list("changes", flat=True)))
    assert "Example revenue?" not in audit and "150000000" not in audit
    assert '"arguments"' not in audit and env["CONTROL_TOKEN"] not in audit

    # A repeated resume must neither reissue the read nor charge the model again.
    count = events.count()
    assert invoke(*demo, "--resume") == "ok"
    assert events.count() == count
