"""One order through a real Celery worker process, started the way production starts it.

The worker logs in to the database as the restricted app role.
"""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from django.conf import settings
from django.db import connection
from redis import Redis

from intake.models import Run, Shop, Status
from intake.tasks import handle_order
from tests.intake.conftest import DOMAIN


@pytest.fixture
def queue() -> Iterator[str]:
    """Name a queue of its own for one test, so no other message reaches the test's worker.

    After the test, passed or failed, the keys of the queue are removed from Redis. The last
    step checks that the test left no key behind: none with the queue's name and no task result.
    """
    name = f"test-{uuid4().hex}"
    redis = Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)
    before = set(map(str, redis.keys()))
    yield name
    redis.delete(name, f"_kombu.binding.{name}", f"_kombu.binding_permanent.{name}")
    new = set(map(str, redis.keys())) - before
    assert not [key for key in new if name in key or key.startswith("celery-task-meta-")]


@pytest.mark.django_db(transaction=True)
def test_real_worker_starts_with_z4j_and_handles_an_order(
    shop: Shop, tmp_path: Path, queue: str
) -> None:
    celery = str(Path(sys.executable).with_name("celery"))
    command = [celery, "-A", "config", "worker", "--pool=solo", "--loglevel=info", "-Q", queue]
    env = os.environ | {
        "POSTGRES_DB": connection.settings_dict["NAME"],  # the test database
        "POSTGRES_USER": settings.POSTGRES_APP_USER,  # the worker logs in as the app role
        "POSTGRES_PASSWORD": os.environ["POSTGRES_APP_PASSWORD"],
    }
    log_file = tmp_path / "worker.log"
    with log_file.open("w") as log:
        worker = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603
        result = handle_order.apply_async((DOMAIN, 1001, "150.00", "USD"), queue=queue)
        try:
            result.get(timeout=60)
        finally:
            worker.terminate()
            worker.wait(timeout=30)
            result.forget()  # removes the task's result from Redis
    assert Run.objects.get().status == Status.HELD
    assert "z4j worker bootstrap" in log_file.read_text()
