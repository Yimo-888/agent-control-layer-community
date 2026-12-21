<a name="english"></a>

# limits

**English** · [简体中文](#zh-cn)

**Purpose:** Order limits in USD at three levels (agent, team, company), each approver's own approval limit, the rules engine that decides whether an order may go ahead or must go to approval, and the limit settings screen. It does not check whether the agent is paused; `agents.services.runnable_agent` does that.

**Where a limit is stored:** in the `order_limit` column of `Company`, `Team`, `Agent` and `User` (`accounts.models.HasOrderLimit`). It is a `Decimal` with two decimal places, in USD. Empty means no limit is set at that level. A person's limit is the largest order that approver may approve themselves. It is not a level of the lookup.

**Main functions:**
- `services.limit_for(agent)`: the one lookup. It returns the first limit that is set, in this order: agent, the agent's team, company, together with the object it comes from: `(limit, source)`, or `(None, None)` when no level has a limit. It runs no query; load the agent with `select_related("team", "company")`. **The rules engine and the limit screen both call it. Do not write the order anywhere else.** Do not use it for what an approver may approve; `approvals.services.may_decide` does that from the approver's own limit only.
- `services.decide(agent, amount, currency)`: the rules engine. It returns `Decision.ALLOW`, or the reason the order must go to approval: `OVER_LIMIT`, `NO_LIMIT`, `WRONG_CURRENCY` (not USD) or `INVALID_AMOUNT` (negative, not a number, or `None` for an amount that could not be read). An order exactly at the limit is allowed. A zero limit cannot be set any more, but one that is already stored still works: only an order of 0.00 is allowed. It reads the limits from the database in one query, so a changed limit counts right away.
- `services.set_limit(holder, amount, actor)`: sets the limit of a company, team, agent or person; `None` removes it. Only an admin of the same company may do it. It refuses zero, a negative amount, an amount that is not a number, more than two decimal places, and more than 12 digits. The change and its audit entry (`limit changed`, with the amount in two decimal places) are saved in one transaction. **It is the only way to change a limit.**
- `forms.LimitForm`: a level and an amount. The amount must be positive, with at most two decimal places; empty removes the limit. Orders above the limit always go to approval, so there is no option for that, and there is no "notify the owner" option in v1.
- `views.AgentLimits`: the limit settings screen of one agent, at `/agents/<id>/limits/`. Admins only; other roles get 403, and another company's agent is not found. It shows:
  - the levels of this agent (company, team, agent) and every active approver, each with its limit;
  - the effective limit and where it comes from, from `limit_for`;
  - the company's ten latest limit changes, from the audit log;
  - one form: choose a level, give the amount, "Apply limit". "Reset to inherited" removes the chosen limit. Both go through `set_limit`.
  - Plain HTML, no JavaScript.

**Not covered:** the screen was checked with the test client and curl, not in a browser. Without JavaScript the amount box does not follow the level that is chosen; it starts with the agent's own limit.

**How to test:** `uv run --env-file .env pytest tests/limits`

---

<a name="zh-cn"></a>

## 订单限额

[English](#english) · **简体中文**

限额以美元计价。`Company`、`Team`、`Agent`、`User` 均通过 `order_limit` 保存可选限额。个人限额只决定审批人能批准多大的订单。

- `services.limit_for` 按智能体、团队、公司的顺序返回第一个已设置的限额及来源。未设置时返回 `(None, None)`。调用方应预加载团队和公司。
- `services.decide` 从数据库读取最新限额。有效的美元订单在金额小于或等于限额时允许通过。金额无效、币种不符、没有限额或超额时送审。是否暂停由 `agents.services.runnable_agent` 检查。
- `services.set_limit` 是唯一修改入口。只有本公司管理员可以使用。限额必须为正数，最多两位小数。空值移除限额。修改和审计写入在同一事务完成。
- `forms.LimitForm` 提供层级和金额字段。“应用限额”保存金额，“恢复继承”清除该层级的限额。切换层级时，输入框不会自动改成新层级的金额。
- `/agents/<id>/limits/` 显示公司、团队、智能体和启用的审批人的限额，当前生效值及来源，以及本公司最近十次限额变更。非管理员返回 403，其他公司的智能体返回 404。

执行 `uv run --env-file .env pytest tests/limits`。
