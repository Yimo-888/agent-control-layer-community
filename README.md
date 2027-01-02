# Agent Control Layer · Community Edition

[![CI on main](https://github.com/Yimo-888/agent-control-layer-community/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Yimo-888/agent-control-layer-community/actions/workflows/ci.yml?query=branch%3Amain)
[![Apache-2.0 license](https://img.shields.io/github/license/Yimo-888/agent-control-layer-community)](LICENSE)

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/README.md) · [Connect an agent](runtime/README.md) · [Contributing](CONTRIBUTING.md)

When an AI agent can't access a product catalog, should it try again, use another source, or stop? Agent Control Layer shows your team where the task stopped, lets a person choose the next step, and records what the agent reports.

**Early release** · The demo uses simulated data and runs without an AI provider account.

## Who it's for

- **A good fit** for teams that run their own agents and need to review blocked tasks, limit tool access, or track reported costs.
- **A poor fit** if you need a sandbox or can't route tool calls through a service you control.

## A blocked task, step by step

The [dashboard](runtime/README.md#dashboard) lists the oldest waiting runs first. In this demo, the catalog agent needs a decision. The **Cost** column shows which runs have a known subtotal and which are still unpriced.

![Demo dashboard with one catalog run awaiting review, three agents and the cost of each recent run](docs/images/dashboard.png)

**1. Waiting for a decision.** The catalog denied access. A reviewer can retry after a fix, switch sources, or stop the task.

![Catalog agent waiting for review after HTTP 403, with Retry after fix, Use another source and Stop task buttons](docs/images/task-blocked.png)

**2. Task completed.** The reviewer chose another source. The agent got permission to read the archive and found the item.

![Timeline of the same task showing the reviewer's choice, permission to read the archive, a successful result and completion](docs/images/task-completed.png)

## Run a blocked task locally

Install [uv](https://docs.astral.sh/uv/) and Docker with Compose. In a POSIX shell, run

```sh
git clone https://github.com/Yimo-888/agent-control-layer-community.git
cd agent-control-layer-community
sh scripts/demo.sh
```

1. Open [Runs](http://127.0.0.1:8000/runs/) and sign in with the demo credentials printed in the terminal.
2. Open **Catalog agent**. The simulated catalog returned HTTP 403. The task is waiting for you.
3. Choose **Use another source**. Refresh after a few seconds. Look for the new permission to read `archive` and the successful result.

The demo binds to loopback on ports 8000, 15432 and 16379. Use a clean checkout without production settings. Each run creates a new demo company in a persistent PostgreSQL volume. Press Ctrl+C, then run `docker compose down` to stop the services. Keep the generated `.env` with its volume.

## What Community Edition includes

| What you can do | Where to look |
| --- | --- |
| Find runs that need review and track agent activity and monthly costs | [Dashboard](runtime/README.md#dashboard) |
| Register agents, manage keys and set rules for each tool | [Agents](agents/README.md) · [Tool policy](runtime/README.md#policy) |
| Review blocked tasks, resume a run or approve an internal ticket | [Runtime](runtime/README.md) · [Example agent](examples/agent.py) |
| Inspect the timeline, estimated costs and results across test cases | [Audit](audit/README.md) · [Evaluations](evals/README.md) |
| Manage company access, teams and roles | [Accounts](accounts/README.md) |
| Try the optional read-only Shopify order flow | [Intake](intake/README.md) · [Limits](limits/README.md) · [Approvals](approvals/README.md) |

## Design decisions

Local test run on 2027-01-01 · **782 tests passed** · **95.61% coverage** · [Run the checks](CONTRIBUTING.md#local-checks)

| Problem | Decision | Trade-off |
| --- | --- | --- |
| A retry could count usage twice | [Check the event key and request fingerprint](runtime/services.py#L155-L185) before counting. | Retries must keep the same key and data. [Test](tests/test_runtime.py#L117-L124) |
| Two people approve the same step | [Lock the task and recheck the pending step](runtime/services.py#L357-L370). | The second reviewer must reload. [Test](tests/test_runtime.py#L203-L225) |
| One company could see another's data | [Filter queries by the signed-in user's company](accounts/views.py#L32-L54). | Each new view needs the same check. [Test](tests/accounts/test_isolation.py#L20-L34) |
| Someone could change the audit trail | [Block updates and deletes in PostgreSQL](audit/migrations/0002_append_only_trigger.py#L3-L13). | Corrections need a new entry. [Test](tests/test_database_role.py#L72-L80) |

## [Connect your own agent](runtime/README.md#connect-your-own-agent)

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

Try the 10-minute walkthrough on the demo server with a local tool and a simulated model response. For your own deployment, [create a company](docs/operations.md) and use the [Python client](sdk/client.py) or the [HTTP API](runtime/README.md#wire-protocol).

The [Python usage helpers](runtime/README.md#python-usage-helpers) turn finished OpenAI Responses, Chat Completions and Anthropic Messages calls into replayable JSON events. They also support streaming and require only the standard library.

## Deployment boundary

The platform sees events sent by a connector. It cannot observe unreported actions, revoke an in-flight request or sandbox an agent. Enforce access at the tool dispatcher, keep write credentials away from the model, and persist private agent state on the agent host. Model usage is self-reported. Human feedback guides the current run and does not retrain a model.

## Open core

Community Edition is free to use and runs on its own under [Apache-2.0](LICENSE). All included features work without a license server. [Possible commercial features](docs/editions.md) include single sign-on, compliance reports and managed hosting, with no release dates set. To try it with your team or explore a collaboration, [open an issue or start a discussion in GitHub Issues](https://github.com/Yimo-888/agent-control-layer-community/issues).

## Documentation

[Code review guide](docs/review.md) · [Operations](docs/operations.md) · [Configuration](config/README.md) · [Security reporting](SECURITY.md)

## Author

[Yimiao Yu](https://github.com/Yimo-888)
