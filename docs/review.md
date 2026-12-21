<a name="english"></a>

# Code review guide

**English** · [简体中文](#zh-cn)

Run `sh scripts/demo.sh` and leave the demo at the simulated `http_403`. Follow one trace from the caller to the review inbox.

| Step | Files | What to verify |
| --- | --- | --- |
| 1 | [Editions](editions.md), [license](../LICENSE), [security](../SECURITY.md) | Scope of this release and the trust boundary |
| 2 | [Demo](../examples/demo.py), [agent](../examples/agent.py) | Tenant isolation, first execution and restart |
| 3 | [Client](../sdk/client.py), [protocol](../runtime/README.md) | HTTPS, bounded retries, redirect handling and stable event keys |
| 4 | [API](../runtime/api.py), [schemas](../runtime/schema.py) | Credentials, size limits, types and business checks |
| 5 | [Models](../runtime/models.py), [services](../runtime/services.py) | Follow `exchange`, `_apply`, `_charge` and `respond` for deduplication, budgets and review |
| 6 | [Company views](../accounts/views.py), [audit services](../audit/services.py), [trigger](../audit/migrations/0002_append_only_trigger.py) | Tenant boundaries, rollback and append-only records |
| 7 | [Run views](../runtime/views.py), [detail page](../runtime/templates/runtime/detail.html) | Who can respond and how the server handles stale replies |
| 8 | [Runtime tests](../tests/test_runtime.py), [process tests](../tests/test_connector.py) | Unauthorized access, duplicate approvals, alternate sources and stop |
| 9 | [Comparison tool](../evals/compare.py), [cases](../evals/cases.json) | Matched IDs, missed cases, latency and prices |
| 10 | [Local settings](../scripts/init_env.py), [CI](../.github/workflows/ci.yml) | Reproducibility, credentials and verification commands |
| 11 | [Language selection](../config/language.py), [tests](../tests/test_language.py) | English defaults, Chinese display and unchanged event values |

Open one pending task in two tabs. Pick another source in one tab. The second tab should reject a stale decision. Confirm that resuming the original task counts the model call only once.

---

<a name="zh-cn"></a>

## 代码审查顺序

[English](#english) · **简体中文**

建议先跑一次 `sh scripts/demo.sh`，让任务暂停在 `http_403`，再沿下表核对每一步。

| 顺序 | 文件 | 审查重点 |
| --- | --- | --- |
| 1 | [版本边界](editions.md#zh-cn)、[许可证](../LICENSE)、[安全说明](../SECURITY.md#zh-cn) | 哪些能力已交付，哪些仍在规划 |
| 2 | [演示入口](../examples/demo.py)、[示例 Agent](../examples/agent.py) | 隔离演示租户，了解首次执行和恢复时各自的行为 |
| 3 | [客户端](../sdk/client.py)、[协议](../runtime/README.md#zh-cn) | HTTPS、有限重试、拒绝跳转、稳定事件键 |
| 4 | [请求入口](../runtime/api.py)、[参数规则](../runtime/schema.py) | 身份验证、大小限制、类型和业务规则 |
| 5 | [数据模型](../runtime/models.py)、[核心事务](../runtime/services.py) | 依次读 `exchange`、`_apply`、`_charge`、`respond`，检查重放、预算和人工审批 |
| 6 | [公司隔离](../accounts/views.py)、[审计写入](../audit/services.py)、[数据库触发器](../audit/migrations/0002_append_only_trigger.py) | 租户边界、事务回滚、审计记录防改写 |
| 7 | [管理页面](../runtime/views.py)、[任务详情](../runtime/templates/runtime/detail.html) | 谁能看、谁能处理、旧页面重复提交会怎样 |
| 8 | [运行时测试](../tests/test_runtime.py)、[跨进程测试](../tests/test_connector.py) | 越权、过期许可、重复审批、切换来源和停止 |
| 9 | [评测工具](../evals/compare.py)、[用例](../evals/cases.json) | 案例是否配对、失败样本、延迟和单价口径 |
| 10 | [环境生成](../scripts/init_env.py)、[持续集成](../.github/workflows/ci.yml) | 检查可复现性、权限和完整测试命令 |
| 11 | [语言设置](../config/language.py)、[切换测试](../tests/test_language.py) | 默认英文、中文界面和原始事件值 |

最后尝试在两个浏览器标签页打开同一待处理任务。一个选择备用来源后，另一个提交旧决定应被拒绝。再次运行同一任务时，原先的模型用量应只记录一次。
