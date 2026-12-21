<a name="english"></a>

# Agent Control Layer · Community Edition

**English** · [简体中文](#zh-cn) · [Connect an agent](runtime/README.md) · [Operations](docs/operations.md) · [Contributing](CONTRIBUTING.md) · [Apache 2.0](LICENSE)

**See where a task stopped, decide what the agent may do next, and verify how it finished.**

A self-hosted control plane for agents you already run. Register multiple agents per company, give each a tool policy and a revocable key, and inspect their reported decisions, tool calls and estimated costs in a shared dashboard. No model provider is required for the demo.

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

Start with the [code review guide](docs/review.md) or the [operations guide](docs/operations.md).

| Guide | Topics |
| --- | --- |
| [Configuration](config/README.md) · [Accounts](accounts/README.md) | Settings, roles, company access and sign-in |
| [Agents](agents/README.md) · [Runtime](runtime/README.md) | Registration, tool policies, feedback and recovery |
| [Limits](limits/README.md) · [Approvals](approvals/README.md) · [Order intake](intake/README.md) | Order policies and review |
| [Audit](audit/README.md) · [Evaluations](evals/README.md) | Trace history and regression reports |

---

<a name="zh-cn"></a>

## Agent Control Layer 社区版

[English](#english) · **简体中文** · [接入协议](runtime/README.md#zh-cn) · [版本范围](docs/editions.md#zh-cn) · [代码阅读顺序](docs/review.md#zh-cn)

企业可以把多个已经在运行的 Agent 接入同一平台，分别设置工具权限和预算。任务遇阻时，管理员能看到出错步骤、原因和已报告的成本，再决定重试、换用获准的来源或停止任务。

### 在本机体验人工接管

准备好 uv 和带 Compose 的 Docker，在终端执行

```sh
git clone https://github.com/Yimo-888/agent-control-layer-community.git
cd agent-control-layer-community
CONTROL_LANGUAGE=zh-hans sh scripts/demo.sh
```

1. 打开[任务列表](http://127.0.0.1:8000/runs/)，选择“简体中文”，用终端生成的本地账号和密码登录。
2. 点击 **Catalog agent**，查看模拟的 `http_403` 和断点 `issue`。
3. 点击 **改用其他数据源**。几秒后刷新，确认备用工具 `archive` 得到单独授权，最终状态变成“已成功”（`succeeded`）。
4. 检查时间线，应该只有一次模拟模型调用，输入 200 个、输出 50 个，共 250 个 token，按示例单价估算 0.000400 美元。

本地演示占用 8000、15432 和 16379 端口，不访问真实模型或第三方工具。每次启动都会新建一个本地演示公司。数据保留在 Docker 卷里，请保留配套生成的 `.env`。用 Ctrl+C 退出网页服务，再执行 `docker compose down` 停止数据库和缓存。请在独立开发环境运行，避免带入生产环境变量。

### 接入自己的 Agent

```mermaid
flowchart LR
    A[企业智能体] --> D[可信工具调用入口]
    D -->|请求授权| P[控制平台 API]
    P -->|允许或拒绝| D
    D -->|仅执行获准的读取| T[已注册工具]
    D -->|结果和用量| P
    P --> S[(PostgreSQL)]
    P -->|任务受阻| H[人工处理]
    H -->|重试、切换或停止| P
    D -->|按追踪 ID 恢复| P
```

从 **智能体 → 连接设置** 设置策略并生成独立密钥，再启用 Agent。把 [Python 客户端](sdk/client.py) 放在可信的工具调用入口。每次读取都先检查授权，收到拒绝、异常或等待人工处理的状态时停止调用。恢复任务时复用相同的 trace ID，并为新的操作生成新的事件键。

平台能记录接入方上报的事件。企业仍需限制 Agent 对网络和数据库的直接访问，并在自己的执行环境保存模型上下文与工具状态。人工反馈用于当前任务的后续决策，不会自动训练模型。

社区版采用 [Apache 2.0](LICENSE)。现有的多 Agent 管理、基础角色、策略、人工介入、审计、用量追踪、SDK 和回归对比工具都在本仓库内。企业身份集成、合规报告和托管服务仍处于规划阶段。

### 中文文档导航

| 文档 | 内容 |
| --- | --- |
| [部署运维](docs/operations.md#zh-cn) · [配置](config/README.md#zh-cn) · [账号](accounts/README.md#zh-cn) | 首次部署、公司、角色和登录 |
| [智能体](agents/README.md#zh-cn) · [接入协议](runtime/README.md#zh-cn) | 注册、工具策略、人工反馈和恢复 |
| [限额](limits/README.md#zh-cn) · [审批](approvals/README.md#zh-cn) · [订单接入](intake/README.md#zh-cn) | 订单策略和审批流程 |
| [审计](audit/README.md#zh-cn) · [评测](evals/README.md#zh-cn) | 追踪记录和回归报告 |
| [参与贡献](CONTRIBUTING.md#zh-cn) · [安全报告](SECURITY.md#zh-cn) | 本地检查和私密报告渠道 |

### 客户端示例

先配置[目录工具策略](runtime/README.md#zh-cn)，并由宿主为每个任务保存一个独立的 `TRACE_ID`。查看 [Python 客户端示例](#connect-your-own-agent)了解首次读取前的授权判断。完整恢复流程见[示例智能体](examples/agent.py)。
