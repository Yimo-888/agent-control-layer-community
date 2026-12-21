<a name="english"></a>

# Contributing

**English** · [简体中文](#zh-cn)

Small, focused pull requests are welcome. For a bug, describe the observed behavior, expected behavior and a minimal synthetic example. Report suspected security issues [privately](SECURITY.md).

## Local checks

Use a separate development database and Redis instance. These tests clear the configured cache. Run from the repository root with uv and Docker Compose installed.

```sh
uv sync --locked
uv run --locked python scripts/init_env.py
docker compose up -d --wait
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked --env-file .env mypy .
uv run --locked --env-file .env python manage.py makemigrations --check --dry-run
uv run --locked --env-file .env python manage.py migrate
uv run --locked --env-file .env pytest
```

Use `uv run --locked --env-file .env pytest --no-cov tests/test_connector.py` for a focused check. The full suite enforces the configured coverage threshold.

## Review checklist

- Keep policy decisions in services and typed contracts in schemas. Include migrations with model changes.
- Scope operations to the caller's company. Test denial, failure and replay paths. Record state transitions and their audit entries atomically.
- Update the relevant module README and test the examples you change.
- Use synthetic fixtures. Keep private extensions, real credentials, customer data and logs out of commits. Review the complete staged diff before pushing.
- Submit only material you can contribute under the project's [Apache 2.0 license](LICENSE).

## Localization

Keep English as the source language. Keep English and Simplified Chinese in the same Markdown file, with English first. Use Django translation tags for UI strings and keep protocol values stable.

Update [the Chinese catalog](locale/zh_Hans/LC_MESSAGES/django.po), preserving placeholders. Keep one message and one translation per entry without wrapping. Compile with GNU gettext and commit both the source and compiled catalogs. End users can run the app without installing gettext.

```sh
msgfmt --check-format -o locale/zh_Hans/LC_MESSAGES/django.mo locale/zh_Hans/LC_MESSAGES/django.po
uv run --locked --env-file .env pytest --no-cov tests/test_language.py
```

---

<a name="zh-cn"></a>

## 参与贡献

[English](#english) · **简体中文**

欢迎提交聚焦单一问题的改动。报告缺陷时，请说明实际行为、预期行为，并提供模拟数据的最小复现。安全问题请[私密报告](SECURITY.md#zh-cn)。

### 本地检查

准备 uv 和带 Compose 的 Docker，使用独立的 PostgreSQL 和 Redis。测试会清空配置的缓存。在仓库根目录执行[本地检查命令](#local-checks)。

只检查连接器可执行 `uv run --locked --env-file .env pytest --no-cov tests/test_connector.py`。完整测试会检查覆盖率。

### 提交前检查

- 将策略决策放在服务层，在 schema 中声明参数类型。模型发生变化时附上相应迁移。
- 按调用者所在公司限制访问。覆盖拒绝、失败和重复请求。状态变更与审计写入应处于同一事务。
- 英文是默认语言。请在同一个 Markdown 文件中维护英文和中文内容，英文在前。修改界面文案后请更新[翻译目录](locale/zh_Hans/LC_MESSAGES/django.po)，保留格式占位符。使用 GNU gettext 执行 `msgfmt --check-format -o locale/zh_Hans/LC_MESSAGES/django.mo locale/zh_Hans/LC_MESSAGES/django.po`，同时提交两个文件。
- 测试只使用模拟数据。请检查完整暂存差异，避免提交私有模块、凭据、客户数据和真实日志。
- 请确保提交内容可按项目的 [Apache 2.0 许可证](LICENSE) 发布。
