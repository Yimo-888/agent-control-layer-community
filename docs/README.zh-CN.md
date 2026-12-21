# Agent Control Layer 社区版

[English](../README.md) · **简体中文** · [接入协议](../runtime/README.zh-CN.md) · [版本范围](editions.zh-CN.md) · [代码阅读顺序](review.zh-CN.md)

企业可以把多个已经在运行的 Agent 接入同一平台，分别设置工具权限和预算。任务遇阻时，管理员能看到出错步骤、原因和已报告的成本，再决定重试、换用获准的来源或停止任务。

## 语言切换

网页首次打开时使用英文。点击登录页或管理页面的“简体中文”即可切换，点击“English”可切回英文。浏览器会保存选择一年。事件键、工具名、API 字段和值、用户输入和审计原文保持不变。

命令行与网页分别设置。演示提示和评测结果默认使用英文，命令前加 `CONTROL_LANGUAGE=zh-hans` 可显示中文。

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

从 **智能体 → 连接设置** 设置策略并生成独立密钥，再启用 Agent。把 [Python 客户端](../sdk/client.py) 放在可信的工具调用入口。每次读取都先检查授权，收到拒绝、异常或等待人工处理的状态时停止调用。恢复任务时复用相同的 trace ID，并为新的操作生成新的事件键。

平台能记录接入方上报的事件。企业仍需限制 Agent 对网络和数据库的直接访问，并在自己的执行环境保存模型上下文与工具状态。人工反馈用于当前任务的后续决策，不会自动训练模型。

社区版采用 [Apache 2.0](../LICENSE)。现有的多 Agent 管理、基础角色、策略、人工介入、审计、用量追踪、SDK 和回归对比工具都在本仓库内。企业身份集成、合规报告和托管服务仍处于规划阶段。

## 中文文档导航

| 文档 | 内容 |
| --- | --- |
| [部署运维](operations.zh-CN.md) · [配置](../config/README.zh-CN.md) · [账号](../accounts/README.zh-CN.md) | 首次部署、公司、角色和登录 |
| [智能体](../agents/README.zh-CN.md) · [接入协议](../runtime/README.zh-CN.md) | 注册、工具策略、人工反馈和恢复 |
| [限额](../limits/README.zh-CN.md) · [审批](../approvals/README.zh-CN.md) · [订单接入](../intake/README.zh-CN.md) | 订单策略和审批流程 |
| [审计](../audit/README.zh-CN.md) · [评测](../evals/README.zh-CN.md) | 追踪记录和回归报告 |
| [参与贡献](../CONTRIBUTING.zh-CN.md) · [安全报告](../SECURITY.zh-CN.md) | 本地检查和私密报告渠道 |

## 客户端示例

先配置[目录工具策略](../runtime/README.zh-CN.md)，并由宿主为每个任务保存一个独立的 `TRACE_ID`。本例展示首次读取前的授权判断。完整恢复流程见[示例智能体](../examples/agent.py)。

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
