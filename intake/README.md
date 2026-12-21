<a name="english"></a>

# intake

**English** · [简体中文](#zh-cn)

**Purpose:** Shopify webhook intake. It receives each order from a shop, checks Shopify's signature, and handles the order once in a Celery task: the rules engine allows it or it goes to the approval inbox. It reads from Shopify only. Nothing is written to Shopify, and no LLM is called yet.

**Main parts:**
- `models.Shop`: a Shopify shop (its `x.myshopify.com` domain, unique) of one company, and the agent that handles its orders. A shop cannot move to another company. Platform staff add shops in the Django admin; there is no delete, and every add and change is written to the company's audit log (`accounts.admin.Audited`).
- `models.Run`: one order handled by an agent. Unique on company, shop and order ID. Status: `running`, then `allowed`, `held` (the rules engine sent it to the inbox) or `stopped` (the agent was paused; the order is in the inbox with the reason "agent paused"). Only the order ID is stored.
- `views.OrderWebhook`: POST `/shopify/webhooks/orders/`. No login and no CSRF token; the signature is the check. It answers 200 as soon as the order is queued, 401 with no body for a bad signature, and 400 for a signed body that is not an order.
- `services.valid_signature(body, signature)`: checks the `X-Shopify-Hmac-Sha256` header against the body with `SHOPIFY_APP_SECRET`. An empty secret makes every signature invalid.
- `services.alert_due(version)`: the version check. It logs a warning when the `X-Shopify-API-Version` header differs from `SHOPIFY_API_VERSION`, and says whether an alert is due: at most once a day for each version received (a mark in the Redis cache that expires after 24 hours), and at most `SHOPIFY_VERSION_ALERT_DAILY_CAP` (10) alerts a day for all versions together. The day of the cap starts at its first alert. After the cap is reached, a new version is only logged. No alert is due while no version is pinned. The order is handled either way. The view queues `send_version_alert` when an alert is due.
- `tasks.send_version_alert(version)`: the Celery task for the alert email. A send that fails with a mail or network error is retried three times, after 1, 2 and 4 minutes; then the task fails and Celery logs the error. After that final failure, `tasks.AlertTask.on_failure` calls `services.forget_alert(version)`, which removes the version's mark: the next delivery with that version raises the alert again the same day. The failed alert still counts towards the daily cap.
- `services.email_version_alert(version)`: writes the email (both versions, to `SHOPIFY_VERSION_ALERT_RECIPIENTS`) and sends it with Django's mail functions. **It sends nothing unless `SHOPIFY_VERSION_ALERT_SENDING` is 1**; it then only logs that no alert was sent.
- `services.read_order(body)`: returns the order ID, `total_price` and `currency`, and nothing else. Customer text such as the order note is never queued or stored. An amount or currency of the wrong form becomes empty, so the order goes to approval.
- `tasks.handle_order(domain, order_id, amount, currency)`: the Celery task. It calls `start_run`, then `finish_run`.
- `services.start_run(domain, order_id, amount, currency)`: calls `agents.services.runnable_agent` first, then creates the run, in one transaction. A second delivery of the same order makes no second run. If the agent is paused, no step of the agent runs: the run is stopped at once and the order goes to the inbox with the reason "agent paused". An order from an unknown shop is dropped, and a warning with the shop domain is logged.
- `services.finish_run(run, amount, currency)`: locks the run, calls `approvals.services.check_order` (the rules engine), closes the run and writes the audit entry (`run allowed`, `run held` or `run stopped`), in one transaction. If the agent was paused after the run started, nothing is decided: the run is stopped and the order goes to the inbox with the reason "agent paused". A run is closed once, and a stopped run stays stopped after the agent is resumed.

**Settings:** `SHOPIFY_APP_SECRET` (the app's client secret), `SHOPIFY_API_VERSION` (the pinned version), `SHOPIFY_VERSION_ALERT_SENDING` (1 switches the alert email on; anything else, or nothing, is off) and `SHOPIFY_VERSION_ALERT_RECIPIENTS` (addresses separated by commas). All come from the environment.

**Not covered:**
- The alert email is not switched on, and no mail server is configured. Before switching it on, add the `EMAIL_*` settings and the sender address from the environment.
- Shopify's signature covers the body only, not the version header. The daily cap limits what an invented version header can cause to 10 emails a day.
- A version that arrives after the cap is reached keeps its mark, so it raises no alert for 24 hours, even when the day of the cap ends sooner.
- A run whose worker dies between `start_run` and `finish_run` stays `running`. A retry of the task finishes it; nothing retries it automatically yet.
- An order from an unknown shop is not kept. Only the log line records it.
- An order is handled from the first delivery that arrives. Later deliveries for the same order ID, including edits, are ignored.
- The payload in `tests/intake/payloads/` follows Shopify's order format but was written by hand. Use synthetic examples in tests.

**How to test:** `uv run --env-file .env pytest tests/intake`. `test_worker.py` starts a real worker process and needs Redis. Its `queue` fixture removes the queue's keys from Redis after the test, passed or failed, and fails the test if a key with the queue's name or a task result is left.

---

<a name="zh-cn"></a>

## Shopify 订单接入

[English](#english) · **简体中文**

接收订单 webhook、校验签名，使用 Celery 处理每笔订单。规则引擎决定放行或送审。示例只读取订单，不会向 Shopify 回写，也不会调用模型。

### 处理流程

1. 平台工作人员通过 Django 后台为公司添加 `Shop`，填写唯一的店铺域名，关联同公司的智能体。店铺不能迁往另一家公司。后台变更写入审计记录。
2. `POST /shopify/webhooks/orders/` 使用 `SHOPIFY_APP_SECRET` 验证原始请求体的签名。密钥为空时始终拒绝。签名无效返回 401，已签名但格式错误的订单返回 400，入队后返回 200。
3. `services.read_order` 只读取订单 ID、总金额和币种。客户备注等文本不会入队。无法解析的金额或币种会触发审批。
4. `tasks.handle_order` 调用 `start_run`。同一公司、店铺和订单编号只能创建一个任务。未知店铺只记警告。若智能体已暂停，任务停止并将订单送审。
5. `finish_run` 锁定任务，再次检查智能体状态，调用 `approvals.services.check_order` 并记录最终结果。终态只写入一次。`running` 表示处理中，`allowed` 表示放行，`held` 表示送审，`stopped` 表示暂停导致任务终止。

### 版本告警与限制

- 当收到的版本与 `SHOPIFY_API_VERSION` 不同时记录警告。未固定版本时不发送告警。版本响应头不在签名覆盖范围内。
- `alert_due` 使用 Redis 在 24 小时内按版本去重，并限制所有版本合计最多十次。超过上限的版本仍保留 24 小时标记。
- 只有 `SHOPIFY_VERSION_ALERT_SENDING=1` 才会尝试发送邮件。收件人由 `SHOPIFY_VERSION_ALERT_RECIPIENTS` 指定。默认关闭，启用前需配置邮件服务和发件人。
- `send_version_alert` 遇到发送错误后按 1、2、4 分钟间隔重试。最终失败会清除该版本的去重标记，但仍计入当日总数。
- 若工作进程在开始和结束之间中断，任务会保持运行中。重试可继续处理，当前未自动重试。重复投递只处理首份数据，包括同一订单之后的编辑。

执行 `uv run --env-file .env pytest tests/intake`。测试使用合成的订单数据，`test_worker.py` 会启动真实工作进程并清理其专用队列。
