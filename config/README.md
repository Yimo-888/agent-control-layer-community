# config

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/config/README.md)

**Purpose:** Project-wide Django configuration. No business rules live here.

**Main parts:**
- `settings.py`: all settings. Deployment values are read from environment variables (see `.env.example`). Every variable except `DEBUG` and the two `SHOPIFY_VERSION_ALERT_*` variables is required; startup fails if one is missing. `POSTGRES_USER` is the role this process logs in as; `POSTGRES_APP_USER` names the restricted role that `migrate` grants rights to (see "Database roles" in [Operations](../docs/operations.md)). It calls `django_stubs_ext.monkeypatch()` so that typed classes such as `ListView[Team]` work at runtime.
- Login rate limiting: `settings.py` adds `django-axes` (app, authentication backend, middleware) and holds the numbers of both rules (`AXES_FAILURE_LIMIT`, `AXES_COOLOFF_TIME`, `LOGIN_USERNAME_FAILURE_LIMIT`, `LOGIN_USERNAME_WINDOW`). `TRUSTED_PROXIES` comes from the environment: the number of reverse proxies in front of the app.
- Cache: `CACHES` is Django's built-in Redis cache (no new package: `redis` comes with Celery). It has a Redis database of its own, `REDIS_CACHE_URL` (database 1 in `.env.example`; the task queue, `REDIS_URL`, is database 0). Startup fails when both variables are the same. `cache.clear()` empties the whole cache database, and is safe for that reason: it cannot reach the queue. **Never clear or flush the queue database (`REDIS_URL`)**: queued orders would be lost. The cache holds short-lived values only, such as the marks and the daily count of the Shopify version alert.
- Shopify version alert: `SHOPIFY_VERSION_ALERT_SENDING` is on only when the environment variable is `1` (default off), and `SHOPIFY_VERSION_ALERT_RECIPIENTS` is a list of addresses. `SHOPIFY_VERSION_ALERT_DAILY_CAP` (10) is the one place that holds the daily cap. No `EMAIL_*` setting is set: no mail server is configured.
- `celery.py`: the Celery app. It reads the Django settings that start with `CELERY_`. It imports `z4j_celery` (pinned to 1.13.2, used unmodified), which starts the z4j agent inside each worker once `Z4J_BRAIN_URL`, `Z4J_TOKEN`, `Z4J_PROJECT_ID` and `Z4J_HMAC_SECRET` are set. Without them the worker logs one line and runs without z4j.
- `views.health`: `/health/` returns 200 when PostgreSQL, the task queue's Redis (`REDIS_URL`) and the cache's Redis (`REDIS_CACHE_URL`) respond, and 503 if any of them fails. The answer names each one: `{"database": "ok", "redis": "ok", "cache": "ok"}`; `redis` is the task queue.
- `urls.py`: root URL routes.
- `wsgi.py`: entry point for production servers.

**How to test:** `uv run --env-file .env pytest tests/test_config.py tests/test_celery.py tests/test_health.py`

## Language

[Language selection](language.py) uses English until a visitor selects Simplified Chinese. Django's language view sets a one-year cookie. Browser preferences affect presentation only. The demo and evaluation tools support `CONTROL_LANGUAGE=zh-hans` separately. See [translation maintenance](../CONTRIBUTING.md).
