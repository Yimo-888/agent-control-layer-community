import importlib
import os

import pytest
from django.conf import settings as django_settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import Client
from redis import Redis

from config import settings


def test_project_boots_and_serves_admin_login(client: Client) -> None:
    assert client.get("/admin/login/").status_code == 200


REQUIRED_SETTINGS = [
    "SECRET_KEY",
    "ALLOWED_HOSTS",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_APP_USER",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "REDIS_URL",
    "REDIS_CACHE_URL",
    "TRUSTED_PROXIES",
    "SHOPIFY_APP_SECRET",
    "SHOPIFY_API_VERSION",
]


@pytest.mark.parametrize("name", REQUIRED_SETTINGS)
def test_missing_required_setting_fails_startup(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)
    with pytest.raises(KeyError, match=name):
        importlib.reload(settings)


def test_cache_in_the_task_queue_database_fails_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_CACHE_URL", os.environ["REDIS_URL"])
    with pytest.raises(ImproperlyConfigured, match="must not be the task queue's database"):
        importlib.reload(settings)


def test_clearing_the_cache_leaves_the_task_queue_database_alone() -> None:
    queue = Redis.from_url(django_settings.CELERY_BROKER_URL)
    queue.set("test-queue-key", 1)
    try:
        cache.set("test-cache-key", 1)
        assert cache.get("test-cache-key") == 1
        assert not queue.exists(cache.make_key("test-cache-key"))  # two different databases
        cache.clear()
        assert cache.get("test-cache-key") is None
        assert queue.exists("test-queue-key")
    finally:
        queue.delete("test-queue-key", cache.make_key("test-cache-key"))


@pytest.mark.parametrize("name", ["DEBUG", "SHOPIFY_VERSION_ALERT_SENDING"])
@pytest.mark.parametrize(("value", "expected"), [("1", True), ("0", False), (None, False)])
def test_switch_is_on_only_when_set_to_1(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str | None, expected: bool
) -> None:
    if value is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, value)
    assert getattr(importlib.reload(settings), name) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, []),
        ("", []),
        ("ops@example.com,owner@example.com", ["ops@example.com", "owner@example.com"]),
    ],
)
def test_alert_recipients_are_a_list_of_addresses_that_is_empty_by_default(
    monkeypatch: pytest.MonkeyPatch, value: str | None, expected: list[str]
) -> None:
    if value is None:
        monkeypatch.delenv("SHOPIFY_VERSION_ALERT_RECIPIENTS", raising=False)
    else:
        monkeypatch.setenv("SHOPIFY_VERSION_ALERT_RECIPIENTS", value)
    recipients = importlib.reload(settings).SHOPIFY_VERSION_ALERT_RECIPIENTS
    assert recipients == expected
