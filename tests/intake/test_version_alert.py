"""The alert for a Shopify delivery with another API version than the pinned one.

Emails go to Django's in-memory mail backend. The marks and the daily count are in the real
Redis cache.
"""

import logging
from collections.abc import Iterator
from smtplib import SMTPServerDisconnected
from unittest.mock import patch

import pytest
import redis
from django.conf import settings as django_settings
from django.core import mail
from django.core.cache import cache
from django.core.mail.backends import locmem
from django.test import Client
from pytest_django.fixtures import Settings

from intake.models import Run, Shop
from intake.services import ALERT_COUNT, ONE_DAY, alert_due, email_version_alert
from intake.tasks import send_version_alert
from tests.intake.conftest import deliver, order, sign

PINNED, OTHER, THIRD = "2026-10", "2026-07", "2026-04"
RECIPIENTS = ["ops@example.com", "owner@example.com"]
MARK = f"shopify-version-alert:{OTHER}"

pytestmark = pytest.mark.usefixtures("eager_tasks")


@pytest.fixture(autouse=True)
def alert_settings(settings: Settings) -> Iterator[None]:
    """Pin a version and switch sending on. The cache is empty before and after a test."""
    settings.SHOPIFY_API_VERSION = PINNED
    settings.SHOPIFY_VERSION_ALERT_SENDING = True
    settings.SHOPIFY_VERSION_ALERT_RECIPIENTS = RECIPIENTS
    cache.clear()
    yield
    cache.clear()


def seconds_left(key: str) -> int:
    """Return the time before a cache key expires, read from Redis itself."""
    location = django_settings.CACHES["default"]["LOCATION"]
    seconds: int = redis.Redis.from_url(location).ttl(cache.make_key(key))
    return seconds


def fail_first_sends(monkeypatch: pytest.MonkeyPatch, error: Exception, times: int) -> list[int]:
    """Make the mail backend raise the error for its first sends. Return the list of attempts."""
    attempts: list[int] = []
    real_send = locmem.EmailBackend.send_messages

    def send(backend: locmem.EmailBackend, messages: list[mail.EmailMessage]) -> int:
        attempts.append(len(attempts) + 1)
        if len(attempts) <= times:
            raise error
        return real_send(backend, messages)

    monkeypatch.setattr(locmem.EmailBackend, "send_messages", send)
    return attempts


@pytest.mark.parametrize(("version", "due"), [(PINNED, False), (OTHER, True), ("", True)])
def test_alert_is_due_and_logged_for_another_version_only(
    caplog: pytest.LogCaptureFixture, version: str, due: bool
) -> None:
    assert alert_due(version) is due
    assert (f"Shopify sent API version {version!r}" in caplog.text) is due


def test_alert_is_due_once_for_each_version_received(caplog: pytest.LogCaptureFixture) -> None:
    assert [alert_due(version) for version in (OTHER, OTHER, THIRD, OTHER)] == [
        True,
        False,
        True,
        False,
    ]
    assert caplog.text.count("the pinned version differs") == 4


def test_mark_of_an_alert_expires_after_one_day_and_the_alert_is_due_again() -> None:
    alert_due(OTHER)
    assert ONE_DAY - 60 < seconds_left(MARK) <= ONE_DAY == 24 * 60 * 60
    cache.delete(MARK)
    assert alert_due(OTHER)


def test_eleventh_alert_of_a_day_is_logged_only(caplog: pytest.LogCaptureFixture) -> None:
    versions = [f"2025-{month:02}" for month in range(1, 12)]
    due = [alert_due(version) for version in versions for _delivery in range(2)]
    assert due == [True, False] * 10 + [False, False]
    assert caplog.text.count("the daily cap of 10 is reached") == 1
    assert f"No alert for API version {versions[10]!r}" in caplog.text


def test_daily_cap_comes_from_one_setting(settings: Settings) -> None:
    settings.SHOPIFY_VERSION_ALERT_DAILY_CAP = 1
    assert [alert_due(OTHER), alert_due(THIRD)] == [True, False]


def test_daily_count_ends_one_day_after_its_first_alert_and_alerts_are_due_again(
    settings: Settings,
) -> None:
    settings.SHOPIFY_VERSION_ALERT_DAILY_CAP = 1
    alert_due(OTHER)
    first = seconds_left(ALERT_COUNT)
    assert ONE_DAY - 60 < first <= ONE_DAY
    cache.touch(ALERT_COUNT, 100)
    assert not alert_due(THIRD)
    assert seconds_left(ALERT_COUNT) <= 100  # a later alert does not make the day longer
    cache.delete(ALERT_COUNT)
    assert alert_due("2026-01")


def test_no_alert_is_due_while_no_version_is_pinned(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    settings.SHOPIFY_API_VERSION = ""
    assert not alert_due(OTHER)
    assert (cache.get(MARK), cache.get(ALERT_COUNT)) == (None, None)
    assert "the pinned version differs" in caplog.text


def test_alert_email_names_both_versions_and_goes_to_the_recipients(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    email_version_alert(OTHER)
    (email,) = mail.outbox
    assert (email.subject, email.to) == ("Shopify API version mismatch", RECIPIENTS)
    assert f"used API version {OTHER!r}" in email.body
    assert f"pinned version is {PINNED!r}" in email.body
    assert f"Alert sent for Shopify API version {OTHER!r}" in caplog.text


def test_nothing_is_sent_while_sending_is_off(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    settings.SHOPIFY_VERSION_ALERT_SENDING = False
    caplog.set_level(logging.INFO)
    assert send_version_alert.delay(OTHER).state == "SUCCESS"
    assert mail.outbox == []
    assert "sending is off" in caplog.text


def test_task_sends_the_alert_email() -> None:
    assert send_version_alert.delay(OTHER).state == "SUCCESS"
    assert len(mail.outbox) == 1


def test_failed_send_is_retried_until_it_works(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = fail_first_sends(monkeypatch, SMTPServerDisconnected(), times=2)
    assert alert_due(OTHER)
    assert send_version_alert.delay(OTHER).state == "SUCCESS"
    assert (attempts, len(mail.outbox)) == ([1, 2, 3], 1)
    assert not alert_due(OTHER)  # the mark stays: the alert was sent


def test_send_is_given_up_after_three_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = fail_first_sends(monkeypatch, ConnectionRefusedError(), times=9)
    assert send_version_alert.delay(OTHER).state == "FAILURE"
    assert (attempts, mail.outbox) == ([1, 2, 3, 4], [])


@pytest.mark.parametrize("error", [ConnectionRefusedError(), ValueError()])
def test_after_the_final_failure_the_next_mismatch_for_the_version_is_due_again(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    fail_first_sends(monkeypatch, error, times=9)
    assert [alert_due(OTHER), alert_due(THIRD)] == [True, True]
    assert send_version_alert.delay(OTHER).state == "FAILURE"
    assert [alert_due(OTHER), alert_due(THIRD)] == [True, False]
    assert cache.get(ALERT_COUNT) == 3  # the failed alert still counts towards the daily cap


def test_retries_wait_one_two_and_four_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_first_sends(monkeypatch, ConnectionRefusedError(), times=9)
    with patch.object(send_version_alert, "retry", wraps=send_version_alert.retry) as retry:
        send_version_alert.delay(OTHER)
    waits = [call.kwargs["countdown"] for call in retry.call_args_list]
    assert waits[:3] == [60, 120, 240]  # the fourth call to retry is the one that gives up


def test_error_that_is_not_a_mail_failure_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = fail_first_sends(monkeypatch, ValueError(), times=9)
    assert send_version_alert.delay(OTHER).state == "FAILURE"
    assert attempts == [1]


def test_delivery_with_another_version_is_handled_and_sends_one_alert(
    client: Client, shop: Shop
) -> None:
    assert deliver(client, version=OTHER).status_code == 200
    assert deliver(client, order(id=1002), version=OTHER).status_code == 200
    assert Run.objects.count() == 2
    assert len(mail.outbox) == 1


def test_delivery_without_a_version_header_sends_an_alert(client: Client, shop: Shop) -> None:
    headers = {"X-Shopify-Hmac-Sha256": sign(order())}
    client.post(
        "/shopify/webhooks/orders/", order(), content_type="application/json", headers=headers
    )
    assert "used API version ''" in mail.outbox[0].body


def test_delivery_with_the_pinned_version_queues_no_alert(client: Client, shop: Shop) -> None:
    with patch("intake.views.send_version_alert.delay") as queued:
        assert deliver(client).status_code == 200
    queued.assert_not_called()


def test_alert_is_queued_with_the_version_received(client: Client, shop: Shop) -> None:
    with patch("intake.views.send_version_alert.delay") as queued:
        deliver(client, version=OTHER)
    queued.assert_called_once_with(OTHER)


def test_delivery_with_a_bad_signature_raises_no_alert(client: Client, shop: Shop) -> None:
    assert deliver(client, signature="bad", version=OTHER).status_code == 401
    assert cache.get(MARK) is None
    assert mail.outbox == []
