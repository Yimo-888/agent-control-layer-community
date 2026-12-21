"""Every login and logout is written to the audit log of the user's company."""

from unittest.mock import patch

import pytest
from django.test import Client

from accounts.models import User
from audit.models import AuditEntry

PHRASE = "a long phrase for the login test"


@pytest.fixture
def member(admin: User) -> User:
    """Return a company user who knows their password."""
    admin.set_password(PHRASE)
    admin.save()
    return admin


def log_in(client: Client, user: User, page: str = "/login/", password: str = PHRASE) -> None:
    client.post(page, {"username": user.username, "password": password})


def test_login_is_recorded(client: Client, member: User) -> None:
    log_in(client, member)
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (member.company, member, "logged in")
    assert (entry.target_type, entry.target_id, entry.changes) == ("accounts.user", member.pk, {})


def test_logout_is_recorded(client: Client, member: User) -> None:
    client.force_login(member)
    client.post("/logout/")
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (member.company, member, "logged out")
    assert (entry.target_type, entry.target_id) == ("accounts.user", member.pk)


def test_logout_without_a_session_records_nothing(client: Client, member: User) -> None:
    client.post("/logout/")
    assert not AuditEntry.objects.exists()


def test_login_through_the_django_admin_is_recorded_too(client: Client, member: User) -> None:
    member.is_staff = True
    member.save()
    log_in(client, member, page="/admin/login/")
    assert AuditEntry.objects.get().action == "logged in"


def test_platform_staff_have_no_company_log_for_their_login(
    client: Client, admin_user: User
) -> None:
    log_in(client, admin_user, page="/admin/login/", password="password")  # noqa: S106
    assert client.get("/admin/").status_code == 200
    client.post("/admin/logout/")
    assert not AuditEntry.objects.exists()


def test_login_fails_when_its_record_cannot_be_written(client: Client, member: User) -> None:
    with patch("accounts.services.record", side_effect=RuntimeError), pytest.raises(RuntimeError):
        log_in(client, member)
    assert client.get("/teams/").headers["Location"] == "/login/?next=/teams/"
