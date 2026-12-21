# 参与贡献

[English](CONTRIBUTING.md) · **简体中文**

欢迎提交聚焦单一问题的改动。报告缺陷时，请说明实际行为、预期行为，并提供模拟数据的最小复现。安全问题请[私密报告](SECURITY.zh-CN.md)。

## 本地检查

准备 uv 和带 Compose 的 Docker，使用独立的 PostgreSQL 和 Redis。测试会清空配置的缓存。在仓库根目录运行以下命令。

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

只检查连接器可执行 `uv run --locked --env-file .env pytest --no-cov tests/test_connector.py`。完整测试会检查覆盖率。

## 提交前检查

- 将策略决策放在服务层，在 schema 中声明参数类型。模型发生变化时附上相应迁移。
- 按调用者所在公司限制访问。覆盖拒绝、失败和重复请求。状态变更与审计写入应处于同一事务。
- 英文是默认语言。更新模块说明时请同步中文文档。修改界面文案后请更新[翻译目录](locale/zh_Hans/LC_MESSAGES/django.po)，保留格式占位符。使用 GNU gettext 执行 `msgfmt --check-format -o locale/zh_Hans/LC_MESSAGES/django.mo locale/zh_Hans/LC_MESSAGES/django.po`，同时提交两个文件。
- 测试只使用模拟数据。请检查完整暂存差异，避免提交私有模块、凭据、客户数据和真实日志。
- 请确保提交内容可按项目的 [Apache 2.0 许可证](LICENSE) 发布。
