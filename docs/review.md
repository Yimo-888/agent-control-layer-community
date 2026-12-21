# 代码审查顺序

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/docs/review.md) · **简体中文**

建议先跑一次 `sh scripts/demo.sh`，让任务暂停在 `http_403`，再沿下表核对每一步。

| 顺序 | 文件 | 审查重点 |
| --- | --- | --- |
| 1 | [版本边界](editions.md)、[许可证](https://github.com/Yimo-888/agent-control-layer-community/blob/main/LICENSE)、[安全说明](../SECURITY.md) | 哪些能力已交付，哪些仍在规划 |
| 2 | [演示入口](https://github.com/Yimo-888/agent-control-layer-community/blob/main/examples/demo.py)、[示例 Agent](https://github.com/Yimo-888/agent-control-layer-community/blob/main/examples/agent.py) | 隔离演示租户，了解首次执行和恢复时各自的行为 |
| 3 | [客户端](https://github.com/Yimo-888/agent-control-layer-community/blob/main/sdk/client.py)、[协议](../runtime/README.md) | HTTPS、有限重试、拒绝跳转、稳定事件键 |
| 4 | [请求入口](https://github.com/Yimo-888/agent-control-layer-community/blob/main/runtime/api.py)、[参数规则](https://github.com/Yimo-888/agent-control-layer-community/blob/main/runtime/schema.py) | 身份验证、大小限制、类型和业务规则 |
| 5 | [数据模型](https://github.com/Yimo-888/agent-control-layer-community/blob/main/runtime/models.py)、[核心事务](https://github.com/Yimo-888/agent-control-layer-community/blob/main/runtime/services.py) | 依次读 `exchange`、`_apply`、`_charge`、`respond`，检查重放、预算和人工审批 |
| 6 | [公司隔离](https://github.com/Yimo-888/agent-control-layer-community/blob/main/accounts/views.py)、[审计写入](https://github.com/Yimo-888/agent-control-layer-community/blob/main/audit/services.py)、[数据库触发器](https://github.com/Yimo-888/agent-control-layer-community/blob/main/audit/migrations/0002_append_only_trigger.py) | 租户边界、事务回滚、审计记录防改写 |
| 7 | [管理页面](https://github.com/Yimo-888/agent-control-layer-community/blob/main/runtime/views.py)、[任务详情](https://github.com/Yimo-888/agent-control-layer-community/blob/main/runtime/templates/runtime/detail.html) | 谁能看、谁能处理、旧页面重复提交会怎样 |
| 8 | [运行时测试](https://github.com/Yimo-888/agent-control-layer-community/blob/main/tests/test_runtime.py)、[跨进程测试](https://github.com/Yimo-888/agent-control-layer-community/blob/main/tests/test_connector.py) | 越权、过期许可、重复审批、切换来源和停止 |
| 9 | [评测工具](https://github.com/Yimo-888/agent-control-layer-community/blob/main/evals/compare.py)、[用例](https://github.com/Yimo-888/agent-control-layer-community/blob/main/evals/cases.json) | 案例是否配对、失败样本、延迟和单价口径 |
| 10 | [环境生成](https://github.com/Yimo-888/agent-control-layer-community/blob/main/scripts/init_env.py)、[持续集成](https://github.com/Yimo-888/agent-control-layer-community/blob/main/.github/workflows/ci.yml) | 检查可复现性、权限和完整测试命令 |
| 11 | [语言设置](https://github.com/Yimo-888/agent-control-layer-community/blob/main/config/language.py)、[切换测试](https://github.com/Yimo-888/agent-control-layer-community/blob/main/tests/test_language.py) | 默认英文、中文界面和原始事件值 |

最后尝试在两个浏览器标签页打开同一待处理任务。一个选择备用来源后，另一个提交旧决定应被拒绝。再次运行同一任务时，原先的模型用量应只记录一次。
