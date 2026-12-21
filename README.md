# Agent Control Layer · Community Edition

**English** · [简体中文](docs/README.zh-CN.md) · [Connect an agent](runtime/README.md) · [Operations](docs/operations.md) · [Contributing](CONTRIBUTING.md) · [Apache 2.0](LICENSE)

**See where a task stopped, decide what the agent may do next, and verify how it finished.**

A self-hosted control plane for agents you already run. Register multiple agents per company, give each a tool policy and a revocable key, and inspect their reported decisions, tool calls and estimated costs in a shared dashboard. No model provider is required for the demo.

## Language

The web app opens in English. Select **简体中文** on the login page or in the dashboard to switch to Simplified Chinese. Select **English** to switch back. The browser remembers your choice for one year. Event keys, tool identifiers, API values and user content keep their original spelling.

The demo and evaluation commands print English by default. Prefix either command with `CONTROL_LANGUAGE=zh-hans` for Chinese prompts and results. The browser has its own language setting.

## Run a blocked task locally

Install [uv](https://docs.astral.sh/uv/) and Docker with Compose. From a POSIX shell run

```sh
git clone https://github.com/Yimo-888/agent-control-layer-community.git
cd agent-control-layer-community
sh scripts/demo.sh
```

1. Open [the runs dashboard](http://127.0.0.1:8000/runs/) with the random username and password printed in the terminal.
2. Click **Catalog agent**. A simulated catalog lookup returned HTTP 403. The run is waiting at `issue`.
3. Choose **Use another source**. Give the agent a few seconds, then refresh. The timeline shows your decision, a new authorization for `archive` and a successful result.

The example reports one simulated call with 200 input tokens, 50 output tokens and an illustrative cost of **$0.000400**. Try **Stop task** on a fresh demo to see where the timeline ends.

The script binds to loopback on ports 8000, 15432 and 16379. It creates a new demo company each time in a persistent local PostgreSQL volume. Use a clean checkout with no production environment variables. Press Ctrl+C to stop the web process, then run `docker compose down` to stop the local services. Keep the generated `.env` with its volume.

## Connect your own agent

```mermaid
flowchart LR
    A[Your agent] --> D[Trusted tool dispatcher]
    D -->|Request permission| P[Control API]
    P -->|Allow or deny| D
    D -->|Allowed reads only| T[Registered tools]
    D -->|Outcome and usage| P
    P --> S[(PostgreSQL)]
    P -->|Blocked step| H[Human review]
    H -->|Retry, alternate or stop| P
    D -->|Resume by trace ID| P
```

As a company admin, register an agent in **Agents**, set its policy under **Connection**, issue a key and resume the agent. For a fresh installation, [create your first company](docs/operations.md). The [protocol guide](runtime/README.md) includes a policy that permits this example.

```python
import os
from uuid import UUID

from sdk.client import Control

# Persist TRACE_ID once per task in your own job store.
control = Control(
    os.environ["CONTROL_URL"], os.environ["CONTROL_TOKEN"], UUID(os.environ["TRACE_ID"])
)
state = control.start("catalog_lookup", "v1", "dev")
if state["status"] == "running" and not state["checkpoint"]:
    if control.authorize("read_1", "catalog", {"item": 42}):
        print("Authorized to read catalog item 42")
```

The [Python client](sdk/client.py) uses the standard library. Any HTTP client can implement the protocol. See [the restartable agent](examples/agent.py) and its [two-process test](tests/test_connector.py).

## What the community edition includes

| Area | What you can verify |
| --- | --- |
| Access | Company-scoped views, teams, roles, pause, key rotation and revocation |
| Tool policy | Allowed reads, strict argument types, bounds, extra fields and period checks |
| Recovery | Durable event keys, replay checks, operator feedback and a checkpoint cursor |
| Writes | Human-approved internal incident tickets with unique business references |
| Audit | Append-only event history, decision codes, attempts and reported model usage |
| Evaluation | [Compare outcome labels, latency and cost](evals/README.md) across matched cases |
| Optional order example | [Read-only Shopify intake](intake/README.md), order limits and approval inbox |

**Deployment boundary.** The platform sees events sent by a connector. It cannot observe unreported actions, revoke an in-flight request or sandbox an agent. Enforce access at the tool dispatcher, keep write credentials away from the model, and persist private agent state on the agent host. Model usage is self-reported. Human feedback guides the current run and does not retrain a model.

## Open core

This repository contains the self-hosted community edition under [Apache-2.0](LICENSE). All features above run without a license server. The [edition policy](docs/editions.md) explains the planned commercial scope. See [security reporting](SECURITY.md) before sharing logs.

## Documentation

Start with the [code review guide](docs/review.md) or the [operations guide](docs/operations.md). Each guide has a matching Simplified Chinese edition.

| Guide | Topics |
| --- | --- |
| [Configuration](config/README.md) · [Accounts](accounts/README.md) | Settings, roles, company access and sign-in |
| [Agents](agents/README.md) · [Runtime](runtime/README.md) | Registration, tool policies, feedback and recovery |
| [Limits](limits/README.md) · [Approvals](approvals/README.md) · [Order intake](intake/README.md) | Order policies and review |
| [Audit](audit/README.md) · [Evaluations](evals/README.md) | Trace history and regression reports |
