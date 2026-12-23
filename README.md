# Agent Control Layer 社区版

[![main 分支 CI](https://github.com/Yimo-888/agent-control-layer-community/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Yimo-888/agent-control-layer-community/actions/workflows/ci.yml?query=branch%3Amain)
[![Apache-2.0 许可证](https://img.shields.io/github/license/Yimo-888/agent-control-layer-community)](https://github.com/Yimo-888/agent-control-layer-community/blob/main/LICENSE)

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/README.md) · **简体中文** · [接入智能体](runtime/README.md) · [参与贡献](CONTRIBUTING.md)

AI 智能体查不到商品目录时，该重试、换个数据源，还是停止任务？Agent Control Layer 让团队看清任务卡在哪一步，由人决定下一步，并记录智能体上报的操作。

**早期版本** · 本地演示使用模拟数据，无需注册模型服务。

## 适合谁

- **适合**自行运行智能体，需要人工处理受阻任务、限制工具权限或查看上报费用的团队。
- **暂不适合**需要沙箱隔离，或无法将工具调用统一交给可信服务处理的场景。

## 一次任务如何从受阻到完成

**1. 等待人工决定。** 商品目录拒绝访问。审核人可以在修复后重试、换个数据源或停止任务。

![目录查询返回 HTTP 403 后，智能体等待人工选择修复后重试、改用其他数据源或停止任务](docs/images/task-blocked.png)

**2. 任务完成。** 审核人选择了其他数据源。智能体获得读取归档库的授权，查到了商品。

![同一任务的时间线显示人工选择、归档库读取授权、查询成功和任务完成](docs/images/task-completed.png)

## 在本机体验任务受阻和恢复

安装 [uv](https://docs.astral.sh/uv/) 和带 Compose 的 Docker，在 POSIX 终端执行

```sh
git clone https://github.com/Yimo-888/agent-control-layer-community.git
cd agent-control-layer-community
CONTROL_LANGUAGE=zh-hans sh scripts/demo.sh
```

1. 打开[任务列表](http://127.0.0.1:8000/runs/)，选择“简体中文”，用终端显示的演示账号和密码登录。
2. 点击 **Catalog agent**。模拟目录返回 HTTP 403，任务正在等待人工决定。
3. 点击 **改用其他数据源**。几秒后刷新，查看时间线中的 `archive` 读取授权和成功结果。

演示使用本机的 8000、15432 和 16379 端口。请在独立开发环境中运行，避免带入生产配置。每次启动都会在持久化 PostgreSQL 卷中新建一家演示公司。按 Ctrl+C 退出，再执行 `docker compose down` 停止服务。请保留与数据卷配套的 `.env`。

## 社区版功能

| 可以做什么 | 相关文档 |
| --- | --- |
| 注册智能体、管理密钥、为每个工具设置规则 | [智能体](agents/README.md) · [读取策略](runtime/README.md#读取策略) |
| 处理受阻任务、恢复运行或批准创建内部工单 | [接入协议](runtime/README.md) · [示例智能体](https://github.com/Yimo-888/agent-control-layer-community/blob/main/examples/agent.py) |
| 查看时间线和估算费用，对比评测结果 | [审计](audit/README.md) · [评测](evals/README.md) |
| 管理公司权限、团队和角色 | [账号](accounts/README.md) |
| 体验可选的 Shopify 只读订单流程 | [订单接入](intake/README.md) · [限额](limits/README.md) · [审批](approvals/README.md) |

## 设计取舍

2026-12-23 本地测试 · **611 项通过** · **覆盖率 95.13%** · [复现步骤](CONTRIBUTING.md#本地检查)

| 问题 | 做法 | 代价 |
| --- | --- | --- |
| 重试可能重复统计用量 | [先核对事件键和请求指纹](https://github.com/Yimo-888/agent-control-layer-community/blob/main/runtime/services.py#L124-L150)，再统计用量。 | 重试必须复用原来的键和内容。[测试](https://github.com/Yimo-888/agent-control-layer-community/blob/main/tests/test_runtime.py#L104-L114) |
| 两个人同时审批同一步骤 | [锁定任务，重新核对待审批步骤](https://github.com/Yimo-888/agent-control-layer-community/blob/main/runtime/services.py#L204-L235)。 | 后提交的人需要刷新页面。[测试](https://github.com/Yimo-888/agent-control-layer-community/blob/main/tests/test_runtime.py#L190-L212) |
| 一家公司可能看到另一家的数据 | [按登录用户所属公司过滤查询](https://github.com/Yimo-888/agent-control-layer-community/blob/main/accounts/views.py#L21-L43)。 | 新增视图也要执行这项检查。[测试](https://github.com/Yimo-888/agent-control-layer-community/blob/main/tests/accounts/test_isolation.py#L20-L34) |
| 审计历史可能被改写 | [由 PostgreSQL 阻止修改和删除](https://github.com/Yimo-888/agent-control-layer-community/blob/main/audit/migrations/0002_append_only_trigger.py#L3-L13)。 | 更正时必须追加新记录。[测试](https://github.com/Yimo-888/agent-control-layer-community/blob/main/tests/test_database_role.py#L72-L80) |

## 接入自己的智能体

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

[创建公司](docs/operations.md)，注册智能体并设置工具策略。可以从 [Python 示例](runtime/README.md#python-示例)开始，或使用任意 HTTP 客户端按[接入协议](runtime/README.md#http-接口)调用。

## 部署边界

平台只能看到连接器上报的事件，无法观察未上报的操作、撤回已发出的请求或为智能体提供沙箱。请在可信的工具调用入口检查权限，让模型接触不到写入凭据，并将智能体的私有状态保存在宿主机上。模型用量由接入方上报。人工反馈只影响当前任务，不会重新训练模型。

## 开源核心（Open core）

社区版免费，采用 [Apache-2.0](https://github.com/Yimo-888/agent-control-layer-community/blob/main/LICENSE) 许可证，可独立部署并完整使用。所有现有功能都不依赖许可证服务器。[未来可能的商业方向](docs/editions.md)包括单点登录、合规报告和托管部署，尚无发布日期。想试用或探讨合作，欢迎在 [GitHub Issues](https://github.com/Yimo-888/agent-control-layer-community/issues) 新建议题或参与讨论。

## 文档

[代码阅读指南](docs/review.md) · [部署运维](docs/operations.md) · [配置](config/README.md) · [安全报告](SECURITY.md)

## 作者

[Yimiao Yu](https://github.com/Yimo-888)
