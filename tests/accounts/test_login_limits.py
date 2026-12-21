"""Login rate limits, tested with real requests through the login pages.

Time does not pass in a test, so `age` makes the stored failures older instead.
"""

from datetime import timedelta

import pytest
from axes.models import AccessAttempt, AccessFailureLog
from django.db.models import F
from django.test import Client, RequestFactory
from pytest_django.fixtures import Settings

from accounts.login_limits import LoginLimitHandler, client_address
from accounts.models import User
from audit.models import AuditEntry
from tests.conftest import make_user

PHRASE = "a long phrase for the login test"
WRONG = "not the phrase"
HOME, OFFICE = "203.0.113.5", "198.51.100.7"
LOCKED, REFUSED, LOGGED_IN = 429, 200, 302


def knows_password(user: User) -> User:
    user.set_password(PHRASE)
    user.save()
    return user


@pytest.fixture
def member(admin: User) -> User:
    """Return a company user who knows their password."""
    return knows_password(admin)


@pytest.fixture
def colleague(member: User) -> User:
    """Return a second user of the same company who knows their password."""
    return knows_password(make_user(member.company))


def log_in(
    client: Client,
    username: str,
    password: str = WRONG,
    address: str = HOME,
    page: str = "/login/",
    forwarded: str | None = None,
) -> int:
    """Post the login form from the address and return the status of the answer."""
    form = {"username": username, "password": password}
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}
    return client.post(page, form, REMOTE_ADDR=address, headers=headers).status_code


def fail(client: Client, username: str, times: int, address: str = HOME) -> None:
    for _ in range(times):
        log_in(client, username, address=address)


def age(minutes: int) -> None:
    """Make every stored failed login this much older."""
    for model in (AccessAttempt, AccessFailureLog):
        model.objects.update(attempt_time=F("attempt_time") - timedelta(minutes=minutes))


@pytest.mark.parametrize("page", ["/login/", "/admin/login/"])
def test_fifth_failed_login_locks_the_username_at_that_address(
    client: Client, member: User, page: str
) -> None:
    member.is_staff = True
    member.save()
    statuses = [log_in(client, member.username, page=page) for _ in range(5)]
    assert statuses == [REFUSED, REFUSED, REFUSED, REFUSED, LOCKED]
    assert log_in(client, member.username, PHRASE, page=page) == LOCKED
    assert client.get("/teams/").status_code == 302


def test_four_failed_logins_do_not_lock(client: Client, member: User) -> None:
    fail(client, member.username, 4)
    assert log_in(client, member.username, PHRASE) == LOGGED_IN


def test_lock_is_for_one_username_at_one_address(
    client: Client, member: User, colleague: User
) -> None:
    fail(client, member.username, 5)
    assert log_in(client, colleague.username, PHRASE) == LOGGED_IN
    assert log_in(Client(), member.username, PHRASE, address=OFFICE) == LOGGED_IN


def test_unknown_username_is_locked_in_the_same_way(client: Client, db: None) -> None:
    fail(client, "nobody", 5)
    assert log_in(client, "nobody") == LOCKED


@pytest.mark.parametrize(("minutes", "status"), [(14, LOCKED), (15, LOGGED_IN)])
def test_lock_ends_after_15_minutes(
    client: Client, member: User, minutes: int, status: int
) -> None:
    fail(client, member.username, 5)
    age(minutes)
    assert log_in(client, member.username, PHRASE) == status


def test_attempts_during_the_lock_do_not_make_it_longer(client: Client, member: User) -> None:
    fail(client, member.username, 5)
    age(10)
    fail(client, member.username, 3)
    age(5)
    assert log_in(client, member.username, PHRASE) == LOGGED_IN


def test_successful_login_resets_the_count(client: Client, member: User) -> None:
    fail(client, member.username, 4)
    assert log_in(client, member.username, PHRASE) == LOGGED_IN
    fail(client, member.username, 4)
    assert log_in(client, member.username, PHRASE) == LOGGED_IN


def fail_from_many_addresses(client: Client, username: str, times: int) -> None:
    """Fail at most four times per address, so only the username-wide rule can lock."""
    for number in range(times):
        log_in(client, username, address=f"192.0.2.{number // 4}")


@pytest.mark.parametrize(("failures", "status"), [(19, LOGGED_IN), (20, LOCKED)])
def test_twenty_failed_logins_lock_the_username_from_a_new_address(
    client: Client, member: User, failures: int, status: int
) -> None:
    fail_from_many_addresses(client, member.username, failures)
    assert log_in(client, member.username, PHRASE, address=OFFICE) == status


@pytest.mark.parametrize(("minutes", "status"), [(59, LOCKED), (60, LOGGED_IN)])
def test_username_wide_lock_counts_one_hour(
    client: Client, member: User, minutes: int, status: int
) -> None:
    fail_from_many_addresses(client, member.username, 20)
    age(minutes)
    assert log_in(client, member.username, PHRASE, address=OFFICE) == status


def test_successful_login_resets_the_username_wide_count(client: Client, member: User) -> None:
    fail_from_many_addresses(client, member.username, 19)
    assert log_in(client, member.username, PHRASE, address=OFFICE) == LOGGED_IN
    fail(client, member.username, 1)
    assert log_in(client, member.username, PHRASE, address=OFFICE) == LOGGED_IN


def test_username_wide_count_is_kept_per_username(
    client: Client, member: User, colleague: User
) -> None:
    fail_from_many_addresses(client, member.username, 19)
    assert log_in(client, colleague.username, PHRASE, address=OFFICE) == LOGGED_IN
    fail(Client(), colleague.username, 1)
    assert log_in(Client(), colleague.username, PHRASE, address=OFFICE) == LOGGED_IN
    fail(Client(), member.username, 1)
    assert log_in(Client(), member.username, PHRASE, address=OFFICE) == LOCKED


def test_failed_logins_older_than_an_hour_are_removed(client: Client, member: User) -> None:
    fail(client, member.username, 2)
    age(60)
    fail(client, member.username, 1)
    assert AccessFailureLog.objects.count() == 1


def test_failed_login_is_recorded_without_the_password(client: Client, member: User) -> None:
    log_in(client, member.username)
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (member.company, None, "login failed")
    assert (entry.target_type, entry.target_id, entry.changes) == ("accounts.user", member.pk, {})
    assert WRONG not in str(AccessAttempt.objects.values().get())


def test_failed_login_for_a_name_without_a_company_user_has_no_log_to_go_to(
    client: Client, admin_user: User
) -> None:
    log_in(client, "nobody")
    log_in(client, admin_user.username, page="/admin/login/")
    assert not AuditEntry.objects.exists()


def test_failed_login_without_a_request_is_not_recorded(member: User) -> None:
    LoginLimitHandler().user_login_failed(None, {"username": member.username}, None)
    assert not AuditEntry.objects.exists()


def test_attempts_that_the_lock_refuses_are_not_recorded(client: Client, member: User) -> None:
    fail(client, member.username, 8)
    log_in(client, member.username, PHRASE)
    assert list(AuditEntry.objects.values_list("action", flat=True)) == ["login failed"] * 5


@pytest.mark.parametrize(
    ("proxies", "forwarded", "expected"),
    [
        (0, None, HOME),
        (0, OFFICE, HOME),
        (1, OFFICE, OFFICE),
        (1, f"10.9.9.9, {OFFICE}", OFFICE),
        (2, f"10.9.9.9, {OFFICE}, 10.0.0.2", OFFICE),
        (2, OFFICE, HOME),
        (1, None, HOME),
        (1, "not an address", HOME),
    ],
    ids=[
        "no proxy",
        "no proxy, forged header",
        "one proxy",
        "one proxy, forged entry on the left",
        "two proxies",
        "fewer entries than proxies",
        "header missing",
        "entry is not an address",
    ],
)
def test_client_address_is_read_with_the_number_of_proxies(
    settings: Settings, proxies: int, forwarded: str | None, expected: str
) -> None:
    settings.TRUSTED_PROXIES = proxies
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}
    request = RequestFactory().get("/", REMOTE_ADDR=HOME, headers=headers)
    assert client_address(request) == expected


def test_lock_follows_the_forwarded_address_behind_a_proxy(
    client: Client, member: User, settings: Settings
) -> None:
    settings.TRUSTED_PROXIES = 1
    proxy = "10.0.0.2"
    for _ in range(5):
        log_in(client, member.username, address=proxy, forwarded=HOME)
    forged = f"{OFFICE}, {HOME}"
    assert log_in(client, member.username, PHRASE, proxy, forwarded=forged) == LOCKED
    assert log_in(client, member.username, PHRASE, proxy, forwarded=OFFICE) == LOGGED_IN


def test_forged_header_does_not_escape_the_lock_without_a_proxy(
    client: Client, member: User
) -> None:
    fail(client, member.username, 5)
    assert log_in(client, member.username, PHRASE, forwarded=OFFICE) == LOCKED
