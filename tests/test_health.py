from unittest.mock import patch

import pytest
from django.db import OperationalError, connection
from django.test import Client
from pytest_django.fixtures import Settings

pytestmark = pytest.mark.django_db
NO_REDIS = "redis://localhost:1/0"  # nothing listens on port 1


def test_health_is_200_when_all_services_respond(client: Client) -> None:
    response = client.get("/health/")
    assert response.status_code == 200
    assert response.json() == {"database": "ok", "redis": "ok", "cache": "ok"}


def test_health_is_503_when_database_is_down(client: Client) -> None:
    with patch.object(connection, "cursor", side_effect=OperationalError):
        response = client.get("/health/")
    assert response.status_code == 503
    assert response.json() == {"database": "error", "redis": "ok", "cache": "ok"}


def test_health_is_503_when_only_the_task_queue_redis_is_down(
    client: Client, settings: Settings
) -> None:
    settings.CELERY_BROKER_URL = NO_REDIS
    response = client.get("/health/")
    assert response.status_code == 503
    assert response.json() == {"database": "ok", "redis": "error", "cache": "ok"}


def test_health_is_503_when_only_the_cache_redis_is_down(
    client: Client, settings: Settings
) -> None:
    settings.CACHES = {"default": settings.CACHES["default"] | {"LOCATION": NO_REDIS}}
    response = client.get("/health/")
    assert response.status_code == 503
    assert response.json() == {"database": "ok", "redis": "ok", "cache": "error"}
