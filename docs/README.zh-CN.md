# Agent Control Layer 社区版

[English](../README.md) · [接入协议](../runtime/README.md) · [版本范围](editions.md) · [代码阅读顺序](review.zh-CN.md)

企业可以把多个已经在运行的 Agent 接入同一平台，分别设置工具权限和预算。任务遇阻时，管理员能看到出错步骤、原因和已报告的成本，再决定重试、换用获准的来源或停止任务。

## 在本机体验人工接管

准备好 uv 和带 Compose 的 Docker，在终端执行

```sh
git clone https://github.com/Yimo-888/agent-control-layer-community.git
cd agent-control-layer-community
sh scripts/demo.sh
```

1. 使用终端生成的临时账号和密码打开 [任务列表](http://127.0.0.1:8000/runs/)。
2. 点击 **Catalog agent**，查看模拟的 `http_403` 和断点 `issue`。
3. 点击 **Use another source**。几秒后刷新，确认备用工具 `archive` 得到单独授权，最终状态变成 `succeeded`。
4. 检查时间线，应该只有一次模拟模型调用，共 250 个 token，按示例单价估算 0.000400 美元。

演示不访问真实模型或第三方工具。每次启动都会新建一个本地演示公司。数据保留在 Docker 卷里，请保留配套生成的 `.env`。用 Ctrl+C 退出网页服务，再执行 `docker compose down` 停止数据库和缓存。请在独立开发环境运行，避免带入生产环境变量。

## 接入自己的 Agent

从 **Agents → Connection** 设置策略并生成独立密钥，再启用 Agent。把 [Python 客户端](../sdk/client.py) 放在可信的工具调用入口。每次读取都先检查授权，收到拒绝、异常或等待人工处理的状态时停止调用。恢复任务时复用相同的 trace ID，并为新的操作生成新的事件键。

平台能记录接入方上报的事件。企业仍需限制 Agent 对网络和数据库的直接访问，并在自己的执行环境保存模型上下文与工具状态。人工反馈用于当前任务的后续决策，不会自动训练模型。

社区版采用 [Apache 2.0](../LICENSE)。现有的多 Agent 管理、基础角色、策略、人工介入、审计、用量追踪、SDK 和回归对比工具都在本仓库内。企业身份集成、合规报告和托管服务仍处于规划阶段。
