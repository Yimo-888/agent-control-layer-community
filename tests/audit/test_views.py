import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from accounts.models import Company, Role, Team, User
from audit.models import AuditEntry
from audit.services import record
from tests.conftest import make_user


def test_logged_out_user_is_sent_to_login(client: Client) -> None:
    response = client.get("/audit/")
    assert response.status_code == 302
    assert response.headers["Location"] == "/login/?next=/audit/"


@pytest.mark.parametrize("role", [Role.APPROVER, Role.VIEWER])
def test_only_an_admin_can_read_the_audit_log(client: Client, company: Company, role: Role) -> None:
    client.force_login(make_user(company, role))
    assert client.get("/audit/").status_code == 403


def test_user_without_a_company_is_rejected(client: Client, db: None) -> None:
    client.force_login(make_user(None, Role.ADMIN))
    assert client.get("/audit/").status_code == 403


def test_admin_sees_only_own_companys_entries(
    client: Client, admin: User, entry: AuditEntry, other_admin: User, other_team: Team
) -> None:
    record(company=other_team.company, actor=other_admin, action="created", target=other_team)
    client.force_login(admin)
    response = client.get("/audit/")
    assert list(response.context["object_list"]) == [entry]
    assert "Other team" not in response.content.decode()


def test_newest_entry_is_first_and_changes_are_shown(
    client: Client, admin: User, entry: AuditEntry, team: Team
) -> None:
    changes = {"name": {"from": "Support", "to": "Customer care"}}
    newest = record(
        company=team.company, actor=admin, action="updated", target=team, changes=changes
    )
    client.force_login(admin)
    response = client.get("/audit/")
    assert list(response.context["object_list"]) == [newest, entry]
    assert "name: Support → Customer care" in response.content.decode()


def test_platform_staff_are_marked_in_the_log(
    client: Client, admin: User, admin_user: User, team: Team
) -> None:
    record(company=team.company, actor=admin_user, action="updated", target=team)
    client.force_login(admin)
    assert "<td>admin (platform staff)</td>" in client.get("/audit/").content.decode()


def test_system_actions_are_shown_as_system(client: Client, admin: User, team: Team) -> None:
    record(company=team.company, actor=None, action="paused", target=team)
    client.force_login(admin)
    assert "<td>system</td>" in client.get("/audit/").content.decode()


def test_log_is_paged_and_does_not_query_per_entry(
    client: Client, admin: User, team: Team, django_assert_num_queries: DjangoAssertNumQueries
) -> None:
    for number in range(51):
        record(company=team.company, actor=admin, action=f"action-{number}", target=team)
    client.force_login(admin)
    with django_assert_num_queries(5):  # session, user, company, count, entries with actors
        first_page = client.get("/audit/")
    assert len(first_page.context["object_list"]) == 50
    assert [e.action for e in client.get("/audit/?page=2").context["object_list"]] == ["action-0"]


@pytest.mark.parametrize(("role", "shown"), [(Role.ADMIN, True), (Role.VIEWER, False)])
def test_only_an_admin_sees_the_audit_log_link(
    client: Client, company: Company, role: Role, shown: bool
) -> None:
    client.force_login(make_user(company, role))
    assert ('href="/audit/"' in client.get("/teams/").content.decode()) is shown
