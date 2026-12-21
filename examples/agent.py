"""A deterministic external agent that can restart at any recorded step."""

import os
import sys
from uuid import UUID

from sdk.client import Control, ControlError


def run(control: Control) -> str:
    """Simulate a denied catalog query and resume after a human decision."""
    state = control.start("lookup_item", "v1", "demo")
    if state["status"] != "running":
        return str(state["status"])
    step = state["checkpoint"]
    if not step:
        state = control.event("plan", "decision", code="request_model")
        if state["status"] != "running":
            return str(state["status"])
        step = state["checkpoint"]
    if step == "plan":
        state = control.event("usage", "usage", model="demo", inputs=200, outputs=50, ms=140)
        if state["status"] != "running":
            return str(state["status"])
        step = state["checkpoint"]
    if step in {"usage", "primary"}:
        if not control.authorize("primary", "catalog", {"item": 42}):
            raise ControlError("Catalog read denied")
        # Simulated tool response. A real dispatcher calls the authorized tool here.
        state = control.event("issue", "blocked", tool="catalog", code="http_403")
        return str(state["status"])
    if step in {"issue", "resume"}:
        choice = state["feedback"]["issue"]["choice"]
        source = {"alternate": "archive", "retry": "catalog"}[choice]
        if not control.authorize("resume", source, {"item": 42}):
            raise ControlError("Resumed read denied")
        control.event("found", "result", tool=source, code="ok", ms=22)
    elif step != "found":
        raise ControlError("Unknown checkpoint")
    return str(control.event("done", "finish", code="ok")["status"])


if __name__ == "__main__":
    print(run(Control(os.environ["CONTROL_URL"], os.environ["CONTROL_TOKEN"], UUID(sys.argv[1]))))
