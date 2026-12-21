# agents

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/agents/README.md)

**Purpose:** The agent registry: a company's admins add, edit and resume AI agents; admins and approvers pause them. It does not run agents; `intake` does (see `intake/README.md`).

**Main parts:**
- `models.Agent`: company, name (unique in the company), description, optional team, status (`active` or `paused`), optional `order_limit` (see `limits/README.md`). New agents start paused, so an admin must resume an agent before it can run. `save()` refuses a team from another company; `update()` and `bulk_update()` are blocked.
- `services.may_set_status(user, status)`: the role rule. Admins and approvers may pause (an emergency stop); only admins may resume.
- `services.set_status(agent, status, actor)`: pauses or resumes an agent and writes the audit entry (`paused` or `resumed`) in one transaction. It raises `PermissionDenied` if `may_set_status` says no. Nothing happens if the agent already has that status.
- `services.runnable_agent(company, agent_id)`: the gate for new runs. It returns the agent only if it is active and in that company, and raises `AgentNotRunnableError` otherwise. **Every new run must call it first, inside the transaction that creates the run.** It reads and locks the agent's row, so a pause counts as soon as it is saved.
- `views`: `/agents/` (every role; admins also get a link to each agent's limit settings screen, see `limits/README.md`), `/agents/add/` and `/agents/<id>/` (admins), POST-only `/agents/<id>/pause/` (admins and approvers) and POST-only `/agents/<id>/resume/` (admins). Add and edit use `accounts.views.EditMixin`, so they write `created` and `updated` audit entries in the same transaction.

**Not covered:** a pause does not interrupt a step of a run that is already in progress. `intake.services.finish_run` stops the run before it decides anything. There is no delete; pause an agent instead.

**How to test:** `uv run --env-file .env pytest tests/agents`
