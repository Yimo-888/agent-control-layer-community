# 应用配置

[English](https://github.com/Yimo-888/agent-control-layer-community/blob/main/config/README.md) · **简体中文**

这里集中管理 Django 配置、路由和 Celery。业务规则放在各模块的服务层。

- `settings.py` 从环境读取配置，使用[环境模板](https://github.com/Yimo-888/agent-control-layer-community/blob/main/.env.example)和 `scripts/init_env.py` 初始化本地环境。`POSTGRES_USER` 为当前进程账号，`POSTGRES_APP_USER` 为迁移后获得受限授权的应用账号。参见[运维指南](../docs/operations.md)。
- `language.py` 让新访客默认看到英文。语言选择使用 Django 的 `set_language` 视图和 Cookie 保存一年。页面按请求加载翻译，API 字段和值保持稳定。终端演示与评测结果可设置 `CONTROL_LANGUAGE=zh-hans`。
- 登录限流由 django-axes 和 `accounts.login_limits` 执行。`TRUSTED_PROXIES` 指定可信反向代理数量。详细规则见[账号模块](../accounts/README.md)。
- `REDIS_URL` 用作队列和结果后端，`REDIS_CACHE_URL` 用作独立的短期缓存。两者地址相同时无法启动。清空缓存会删除整个缓存数据库，请勿清空队列。
- `SHOPIFY_VERSION_ALERT_SENDING` 默认为 0，`SHOPIFY_VERSION_ALERT_RECIPIENTS` 使用英文逗号分隔收件人。当前未配置邮件服务器。每 24 小时最多触发十次版本告警。
- `celery.py` 加载以 `CELERY_` 开头的设置。仅当提供 `Z4J_BRAIN_URL`、`Z4J_TOKEN`、`Z4J_PROJECT_ID` 和 `Z4J_HMAC_SECRET` 时，工作进程才会启动 z4j 连接器。
- `urls.py` 管理路由，`wsgi.py` 为服务入口。`/health/` 检查 PostgreSQL、队列和缓存。全部正常时返回 200，否则返回 503。

执行 `uv run --env-file .env pytest tests/test_config.py tests/test_celery.py tests/test_health.py tests/test_language.py`。
