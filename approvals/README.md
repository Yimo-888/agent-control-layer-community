# approvals

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/approvals/README.md)

**Purpose:** The approval inbox. An order that the rules engine does not allow becomes a pending approval; an admin or approver approves or rejects it once. In v1 a decision is only recorded. Nothing is written to Shopify.

**Main parts:**
- `models.Approval`: company, agent, order reference, amount (empty when it could not be read), currency, reason (over the limit, no limit set, wrong currency, invalid amount, agent paused), status (`pending`, `approved`, `rejected`). `save()` checks every field and refuses an agent from another company; `update()` and `bulk_update()` are blocked.
- `services.check_order(agent, order_ref, amount, currency)`: asks the rules engine (`limits.services.decide`). It returns `None` when the order may go ahead. Otherwise it creates the pending approval with the engine's reason and writes the `approval requested` audit entry, in one transaction. The amount may be text as the shop sent it; one that cannot be read (not a number, negative, more than two decimal places, too large) gives an approval with no amount and the reason `invalid amount`. `intake.services.finish_run` calls it for each order.
- `services.hold_order(agent, order_ref, amount, currency, reason)`: puts an order in the inbox with a given reason and writes the same audit entry. `check_order` uses it, and `intake` uses it with `models.AGENT_PAUSED` for an order of a paused agent.
- `services.may_decide(user, approval, status)`: the authority rule.
  - An admin of the company may approve or reject any order.
  - An approver may reject any order.
  - An approver may approve only a USD order within their own `order_limit`. With no limit of their own, an approver cannot approve. No approver can approve an order whose amount could not be read.
  - **It never uses `limits.services.limit_for`.** The agent, team and company limits say what an agent may do alone, not what an approver may approve.
- `services.resolve(approval, status, actor)`: approves or rejects and writes the audit entry (`approved` or `rejected`) in one transaction. It locks the row first. It raises `PermissionDenied` if `may_decide` says no, and `AlreadyDecidedError` if the approval is no longer pending, so a decision is final.
- `services.may_open_inbox(user)`: admins and approvers; viewers get 403.
- `views`: `/approvals/` (pending approvals of the own company, oldest first, 50 per page) and POST-only `/approvals/<id>/approve/` and `/approvals/<id>/reject/`. A second decision gets 409. The Approve button is shown only when the user may approve that order.

**Not covered:** the order reference is plain text (the Shopify order ID). It is not a link to the run.

**How to test:** `uv run --env-file .env pytest tests/approvals`
