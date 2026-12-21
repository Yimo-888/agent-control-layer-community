<a name="english"></a>

# agents

**English** · [简体中文](#zh-cn)

**Purpose:** The agent registry: a company's admins add, edit and resume AI agents; admins and approvers pause them. It does not run agents; `intake` does (see `intake/README.md`).

**Main parts:**
- `models.Agent`: company, name (unique in the company), description, optional team, status (`active` or `paused`), optional `order_limit` (see `limits/README.md`). New agents start paused, so an admin must resume an agent before it can run. `save()` refuses a team from another company; `update()` and `bulk_update()` are blocked.
- `services.may_set_status(user, status)`: the role rule. Admins and approvers may pause (an emergency stop); only admins may resume.
- `services.set_status(agent, status, actor)`: pauses or resumes an agent and writes the audit entry (`paused` or `resumed`) in one transaction. It raises `PermissionDenied` if `may_set_status` says no. Nothing happens if the agent already has that status.
- `services.runnable_agent(company, agent_id)`: the gate for new runs. It returns the agent only if it is active and in that company, and raises `AgentNotRunnableError` otherwise. **Every new run must call it first, inside the transaction that creates the run.** It reads and locks the agent's row, so a pause counts as soon as it is saved.
- `views`: `/agents/` (every role; admins also get a link to each agent's limit settings screen, see `limits/README.md`), `/agents/add/` and `/agents/<id>/` (admins), POST-only `/agents/<id>/pause/` (admins and approvers) and POST-only `/agents/<id>/resume/` (admins). Add and edit use `accounts.views.EditMixin`, so they write `created` and `updated` audit entries in the same transaction.

**Not covered:** a pause does not interrupt a step of a run that is already in progress. `intake.services.finish_run` stops the run before it decides anything. There is no delete; pause an agent instead.

**How to test:** `uv run --env-file .env pytest tests/agents`

---

<a name="zh-cn"></a>

## 智能体注册与启停

[English](#english) · **简体中文**

管理员可添加、编辑、启用智能体。管理员和审批人均可紧急暂停。外部智能体通过[运行时 API](../runtime/README.md#zh-cn)接入，Shopify 订单通过[订单入口](../intake/README.md#zh-cn)接入。

- `models.Agent` 包含公司、公司内唯一的名称、描述、可选团队、状态和可选订单限额。新智能体默认暂停，保存时检查公司和团队。禁止批量绕过检查。
- `services.may_set_status` 检查权限，`set_status` 在同一事务内更新状态并写审计记录。状态不变时不做额外写入。
- `services.runnable_agent` 在事务中锁定智能体记录并确认公司和启用状态。创建任务前先调用该函数。暂停能阻止后续请求，无法撤回已发出的请求。
- 所有公司成员都可查看 `/agents/`。管理员可使用 `/agents/add/` 和 `/agents/<id>/`。通过 POST 调用 `pause/` 或 `resume/`。页面不提供删除操作。

执行 `uv run --env-file .env pytest tests/agents`。
