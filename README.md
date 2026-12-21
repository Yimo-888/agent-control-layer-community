# Agent Control Layer 社区版

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/README.md) · **简体中文** · [接入协议](runtime/README.md) · [版本范围](docs/editions.md) · [代码阅读顺序](docs/review.md)

企业可以把多个已经在运行的 Agent 接入同一平台，分别设置工具权限和预算。任务遇阻时，管理员能看到出错步骤、原因和已报告的成本，再决定重试、换用获准的来源或停止任务。

## 在本机体验人工接管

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

## 接入自己的 Agent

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

从 **智能体 → 连接设置** 设置策略并生成独立密钥，再启用 Agent。把 [Python 客户端](https://github.com/Yimo-888/agent-control-layer-community/blob/main/sdk/client.py) 放在可信的工具调用入口。每次读取都先检查授权，收到拒绝、异常或等待人工处理的状态时停止调用。恢复任务时复用相同的 trace ID，并为新的操作生成新的事件键。

平台能记录接入方上报的事件。企业仍需限制 Agent 对网络和数据库的直接访问，并在自己的执行环境保存模型上下文与工具状态。人工反馈用于当前任务的后续决策，不会自动训练模型。

社区版采用 [Apache 2.0](https://github.com/Yimo-888/agent-control-layer-community/blob/main/LICENSE)。现有的多 Agent 管理、基础角色、策略、人工介入、审计、用量追踪、SDK 和回归对比工具都在本仓库内。企业身份集成、合规报告和托管服务仍处于规划阶段。

## 中文文档导航

| 文档 | 内容 |
| --- | --- |
| [部署运维](docs/operations.md) · [配置](config/README.md) · [账号](accounts/README.md) | 首次部署、公司、角色和登录 |
| [智能体](agents/README.md) · [接入协议](runtime/README.md) | 注册、工具策略、人工反馈和恢复 |
| [限额](limits/README.md) · [审批](approvals/README.md) · [订单接入](intake/README.md) | 订单策略和审批流程 |
| [审计](audit/README.md) · [评测](evals/README.md) | 追踪记录和回归报告 |
| [参与贡献](CONTRIBUTING.md) · [安全报告](SECURITY.md) | 本地检查和私密报告渠道 |

## 客户端示例

先配置[目录工具策略](runtime/README.md)，并由宿主为每个任务保存一个独立的 `TRACE_ID`。下方示例演示首次读取前的授权判断。完整恢复流程见[示例智能体](https://github.com/Yimo-888/agent-control-layer-community/blob/main/examples/agent.py)。

```python
import os
from uuid import UUID

from sdk.client import Control

# 在宿主的任务存储中为每个任务保存一个固定的 TRACE_ID。
control = Control(
    os.environ["CONTROL_URL"], os.environ["CONTROL_TOKEN"], UUID(os.environ["TRACE_ID"])
)
state = control.start("catalog_lookup", "v1", "dev")
if state["status"] == "running" and not state["checkpoint"]:
    if control.authorize("read_1", "catalog", {"item": 42}):
        print("已获准读取目录中的第 42 项")
```
