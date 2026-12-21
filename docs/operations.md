<a name="english"></a>

# Running the community edition

**English** · [简体中文](#zh-cn)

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

---

<a name="zh-cn"></a>

## 部署与运维

[English](#english) · **简体中文**

请使用独立的开发环境，安装 uv 和带有 Compose 的 Docker。默认使用 Python 3.12。PostgreSQL、Redis 和网页服务分别在本机监听 15432、16379 和 8000 端口。

### 创建第一家公司

请执行上方的[初始化命令](#create-your-first-company)。

1. 用超级用户登录 `/admin/`，点击“简体中文”。创建公司，再添加一位属于该公司的用户，将角色设为“管理员”。无需授予员工或超级用户权限。
2. 退出后台，在 `/login/` 用公司管理员身份登录。打开“智能体”，添加一个智能体并进入“连接设置”。
3. 保存[策略示例](../runtime/README.md#zh-cn)，生成密钥并存入可信执行环境。启用智能体，本机服务地址为 `http://127.0.0.1:8000`。
4. 在“任务”页查看时间线。在“智能体”页暂停运行或吊销密钥。

上面的本地开发命令使用数据库所有者角色。[演示程序](../examples/demo.py)会切换为受限角色。接入智能体 API 无需启动 Celery。若使用 Shopify 订单示例，另开终端执行 `uv run --locked --env-file .env celery -A config worker`。

### 数据库角色

新建数据卷时会初始化两个角色。`POSTGRES_USER` 拥有架构及迁移权限。每次迁移后，[授权函数](../accounts/apps.py)赋予 `POSTGRES_APP_USER` 行级增删改查权限。应用角色不能删除表、清空整张表或关闭[审计触发器](../audit/migrations/0002_append_only_trigger.py)。

正式部署时，将受限账号和密码作为网页服务及工作进程的 `POSTGRES_USER` 和 `POSTGRES_PASSWORD`，同时将 `POSTGRES_APP_USER` 设置为同一个受限角色。只有迁移任务需要数据库所有者凭据。不要在生产数据库上跑测试。

请妥善保存与数据卷配套的 `.env`。仅修改文件不会更新已初始化的数据库密码。`docker compose down` 会停止服务并保留数据库。

### Redis

`REDIS_URL` 用作任务队列和结果存储，`REDIS_CACHE_URL` 用作短期缓存。两者须使用不同的数据库。应用会拒绝相同的地址，但不同别名仍可能指向同一数据库。不要清空队列。测试会清空缓存，应使用独立测试服务。`/health/` 检查数据库和两个 Redis 连接。

### 上线检查

- 使用生产级 WSGI 服务和 HTTPS，设置安全的会话及 CSRF Cookie、独立生产密钥、受限的 `ALLOWED_HOSTS` 和 `DEBUG=0`。在目标环境执行 `python manage.py check --deploy`，检查输出。不要在生产环境运行演示程序。
- `TRUSTED_PROXIES` 应等于会向 `X-Forwarded-For` 追加客户端地址的可信代理数量。只允许这些代理访问应用。设置为 0 时直接使用连接地址。详见[登录限流](../accounts/README.md#zh-cn)。
- 限制数据库、缓存和备份的访问权限。日志中不要记录授权头、请求正文或人工备注。为本地检查点设置保留期限。
- 每个智能体都应使用独立凭据，并通过可信入口调用工具。确保智能体不能直接访问敏感数据。为拒绝请求和结果未知的操作准备人工核实流程。
- 本地生成的 Shopify 密钥只供测试使用。接入真实服务前请配置签名验证和 API 版本。告警邮件默认关闭，详见[订单接入](../intake/README.md#zh-cn)。
