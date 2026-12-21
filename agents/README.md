# 智能体注册与启停

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/agents/README.md) · **简体中文**

管理员可添加、编辑、启用智能体。管理员和审批人均可紧急暂停。外部智能体通过[运行时 API](../runtime/README.md)接入，Shopify 订单通过[订单入口](../intake/README.md)接入。

- `models.Agent` 包含公司、公司内唯一的名称、描述、可选团队、状态和可选订单限额。新智能体默认暂停，保存时检查公司和团队。禁止批量绕过检查。
- `services.may_set_status` 检查权限，`set_status` 在同一事务内更新状态并写审计记录。状态不变时不做额外写入。
- `services.runnable_agent` 在事务中锁定智能体记录并确认公司和启用状态。创建任务前先调用该函数。暂停能阻止后续请求，无法撤回已发出的请求。
- 所有公司成员都可查看 `/agents/`。管理员可使用 `/agents/add/` 和 `/agents/<id>/`。通过 POST 调用 `pause/` 或 `resume/`。页面不提供删除操作。

执行 `uv run --env-file .env pytest tests/agents`。
