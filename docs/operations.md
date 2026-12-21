# Running the community edition

**English** · [简体中文](https://github.com/Yimo-888/agent-control-layer-community/blob/zh-cn/docs/operations.md)

Use a dedicated development checkout with [uv](https://docs.astral.sh/uv/) and Docker Compose. The local setup uses Python 3.12, PostgreSQL and Redis. Allocate ports 15432 and 16379 on loopback to the two data services. The demo web server uses port 8000.

## Create your first company

```sh
uv sync --locked
uv run --locked python scripts/init_env.py
docker compose up -d --wait
uv run --locked --env-file .env python manage.py migrate
uv run --locked --env-file .env python manage.py createsuperuser
uv run --locked --env-file .env python manage.py runserver 127.0.0.1:8000
```

1. Use the local superuser at `/admin/` to add a company and a user with that company and the **Admin** role. Leave staff and superuser privileges off for the company user.
2. Sign out and use that company account at `/login/`. Add an agent and open **Connection**.
3. Save the [example policy](../runtime/README.md), issue a key and store it in the trusted agent host. Resume the agent. The local service origin is `http://127.0.0.1:8000`.
4. Use **Runs** to inspect the timeline. Use **Agents** to pause or revoke access.

The development commands above use local database owner credentials for convenience. The [demo](../examples/demo.py) switches to the app role for the web process. For the optional Shopify order flow, run `uv run --locked --env-file .env celery -A config worker` separately. No worker is needed for the agent API.

## Database roles

PostgreSQL initializes two roles on first startup. `POSTGRES_USER` owns the schema and runs migrations. Each migration grants the app role (`POSTGRES_APP_USER`) row access via [grant_app_role](../accounts/apps.py). The app role cannot drop or truncate tables or disable the [audit trigger](../audit/migrations/0002_append_only_trigger.py).

For deployments, supply the restricted role and its password as `POSTGRES_USER` and `POSTGRES_PASSWORD` to the web service and workers. Set `POSTGRES_APP_USER` to the same restricted role name. Give the owner credentials only to the migration job. Keep migrations and tests out of production request paths.

Keep the local `.env` associated with its database volume. Changing a password in that file alone does not change an initialized database. `docker compose down` stops the services and preserves the database.

## Redis

Use distinct Redis databases for `REDIS_URL` (Celery queue and task results) and `REDIS_CACHE_URL` (short-lived cache). The app checks for identical URLs, which cannot detect every alias for the same endpoint. Never flush the queue. Tests clear the cache and need dedicated test services. The `/health/` endpoint probes PostgreSQL and both Redis connections.

## Deployment checklist

- Use a production WSGI server, HTTPS, secure session and CSRF cookies, production secrets, restricted `ALLOWED_HOSTS` and `DEBUG=0`. Review `python manage.py check --deploy` in the target environment. Keep local demo credentials and services out of production.
- Set `TRUSTED_PROXIES` to the number of trusted proxies that append the client address to `X-Forwarded-For`. Restrict ingress to those proxies. Zero uses the connection address directly. See [login throttling](../accounts/README.md).
- Keep PostgreSQL, Redis and backups private. Prevent proxy and application logs from capturing bearer tokens, request bodies or operator notes. Apply retention rules to checkpoints on the agent host.
- Give every agent its own trusted dispatcher and narrowly scoped tool credentials. Verify that direct access to sensitive stores is blocked outside that dispatcher. Prepare an incident procedure for rejected calls and ambiguous outcomes.
- The sample Shopify secret is generated locally for tests. Configure webhook verification and a pinned version before enabling a real integration. Alert mail is disabled by default. See [intake limitations](../intake/README.md).
