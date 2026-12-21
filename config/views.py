"""Operational views. No business rules live here."""

import logging
from collections.abc import Callable
from functools import partial

from django.conf import settings
from django.db import DatabaseError, connection
from django.http import HttpRequest, JsonResponse
from redis import Redis, RedisError

logger = logging.getLogger(__name__)


def _ping_database() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")


def _ping_redis(url: str) -> None:
    Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1).ping()


def _status(ping: Callable[[], None]) -> str:
    try:
        ping()
    except (DatabaseError, RedisError):
        logger.exception("Health check failed")
        return "error"
    return "ok"


def health(request: HttpRequest) -> JsonResponse:
    """Report whether the database, the task queue's Redis and the cache's Redis respond.

    Returns 503 if any of them fails.
    """
    statuses = {
        "database": _status(_ping_database),
        "redis": _status(partial(_ping_redis, settings.CELERY_BROKER_URL)),
        "cache": _status(partial(_ping_redis, settings.CACHES["default"]["LOCATION"])),
    }
    healthy = all(status == "ok" for status in statuses.values())
    return JsonResponse(statuses, status=200 if healthy else 503)
