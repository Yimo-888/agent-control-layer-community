import os

import pytest

from config import celery_app


def test_broker_and_result_backend_come_from_redis_url() -> None:
    assert celery_app.conf.broker_url == os.environ["REDIS_URL"]
    assert celery_app.conf.result_backend == os.environ["REDIS_URL"]


def test_task_runs_in_eager_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)

    @celery_app.task
    def add(x: int, y: int) -> int:
        return x + y

    assert add.delay(2, 3).get() == 5
