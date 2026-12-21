# Contributing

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
