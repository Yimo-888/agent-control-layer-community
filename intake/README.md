# intake

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/intake/README.md)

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
