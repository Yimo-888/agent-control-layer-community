"""Every change platform staff make in the Django admin is in the company's audit log."""

import json
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Permission
from django.test import Client

from accounts.models import Company, Role, Team, User
from audit.models import AuditEntry
from tests.conftest import make_user

NEW_PASSWORD = "a-long-test-password-1"  # noqa: S105


def user_form(user: User, **changes: object) -> dict[str, object]:
    """Return the admin's change form for the user as the page sends it, plus the given changes."""
    joined = {
        "_0": user.date_joined.strftime("%Y-%m-%d"),
        "_1": user.date_joined.strftime("%H:%M:%S"),
    }
    return {
        "username": user.username,
        "company": user.company_id or "",
        "role": user.role,
        "is_active": "on",
        **{
            f"{prefix}date_joined{part}": value
            for part, value in joined.items()
            for prefix in ("", "initial-")
        },
    } | changes


def test_adding_a_company_is_recorded(admin_client: Client, admin_user: User) -> None:
    admin_client.post("/admin/accounts/company/add/", {"name": "New Co"})
    entry = AuditEntry.objects.get()
    assert entry.company == Company.objects.get(name="New Co")
    assert (entry.actor, entry.action, entry.target_type) == (
        admin_user,
        "created",
        "accounts.company",
    )
    assert entry.changes == {"name": {"from": None, "to": "New Co"}}


@pytest.mark.parametrize("model", ["company", "team"])
def test_renaming_a_company_or_team_is_recorded(
    admin_client: Client, admin_user: User, team: Team, model: str
) -> None:
    target: Company | Team = team.company if model == "company" else team
    old_name = target.name
    form = {"name": "Renamed", "company": team.company_id}
    admin_client.post(f"/admin/accounts/{model}/{target.pk}/change/", form)
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (team.company, admin_user, "updated")
    assert (entry.target_type, entry.target_id) == (f"accounts.{model}", target.pk)
    assert entry.changes == {"name": {"from": old_name, "to": "Renamed"}}


def test_adding_a_team_is_recorded(admin_client: Client, company: Company) -> None:
    admin_client.post("/admin/accounts/team/add/", {"name": "Returns", "company": company.pk})
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.action, entry.target_label) == (company, "created", "Returns")


def test_adding_a_user_is_recorded_without_the_password(
    admin_client: Client, admin_user: User, company: Company
) -> None:
    form = {
        "username": "new-admin",
        "usable_password": "true",
        "password1": NEW_PASSWORD,
        "password2": NEW_PASSWORD,
        "company": company.pk,
        "role": Role.ADMIN,
    }
    assert admin_client.post("/admin/accounts/user/add/", form).status_code == 302
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (company, admin_user, "created")
    assert entry.target_id == User.objects.get(username="new-admin").pk
    assert entry.changes["role"] == {"from": None, "to": Role.ADMIN}
    assert entry.changes["company"]["to"] == company.pk
    assert "password" not in json.dumps(entry.changes)


def test_changing_a_users_role_is_recorded(
    admin_client: Client, admin_user: User, approver: User
) -> None:
    form = user_form(approver, role=Role.ADMIN)
    admin_client.post(f"/admin/accounts/user/{approver.pk}/change/", form)
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (approver.company, admin_user, "updated")
    assert entry.changes == {"role": {"from": Role.APPROVER, "to": Role.ADMIN}}


def test_giving_a_user_a_permission_is_recorded_by_id(admin_client: Client, admin: User) -> None:
    permission = Permission.objects.get(codename="view_company")
    form = user_form(admin, user_permissions=[permission.pk])
    admin_client.post(f"/admin/accounts/user/{admin.pk}/change/", form)
    assert AuditEntry.objects.get().changes == {
        "user_permissions": {"from": [], "to": [permission.pk]}
    }


def test_setting_a_users_password_is_recorded_without_the_password(
    admin_client: Client, admin_user: User, admin: User
) -> None:
    form = {"usable_password": "true", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD}
    response = admin_client.post(f"/admin/accounts/user/{admin.pk}/password/", form)
    assert response.status_code == 302
    admin.refresh_from_db()
    assert admin.check_password(NEW_PASSWORD)
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.target_id) == (admin.company, admin_user, admin.pk)
    assert (entry.action, entry.changes) == ("password changed", {})


def test_password_form_that_is_refused_is_not_recorded(admin_client: Client, admin: User) -> None:
    form = {"usable_password": "true", "password1": NEW_PASSWORD, "password2": "another"}
    assert admin_client.post(f"/admin/accounts/user/{admin.pk}/password/", form).status_code == 200
    assert admin_client.get(f"/admin/accounts/user/{admin.pk}/password/").status_code == 200
    assert not AuditEntry.objects.exists()


def test_change_to_staff_without_a_company_has_no_company_log_to_go_to(
    admin_client: Client,
) -> None:
    staff = make_user(None)
    form = user_form(staff, is_staff="on")
    assert admin_client.post(f"/admin/accounts/user/{staff.pk}/change/", form).status_code == 302
    form = {"usable_password": "true", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD}
    assert admin_client.post(f"/admin/accounts/user/{staff.pk}/password/", form).status_code == 302
    assert not AuditEntry.objects.exists()


def test_saving_without_a_change_records_nothing(admin_client: Client, approver: User) -> None:
    url = f"/admin/accounts/user/{approver.pk}/change/"
    assert admin_client.post(url, user_form(approver)).status_code == 302
    assert not AuditEntry.objects.exists()


def test_refused_change_is_not_recorded(admin_client: Client, admin: User) -> None:
    form = user_form(admin, role=Role.VIEWER)
    response = admin_client.post(f"/admin/accounts/user/{admin.pk}/change/", form)
    assert "at least one active admin" in response.content.decode()
    assert not AuditEntry.objects.exists()


@pytest.mark.parametrize("model", ["team", "user"])
def test_django_admin_refuses_to_move_a_team_or_user_to_another_company(
    admin_client: Client, team: Team, approver: User, other_company: Company, model: str
) -> None:
    target: Team | User = team if model == "team" else approver
    form = (
        {"name": team.name, "company": other_company.pk}
        if model == "team"
        else user_form(approver, company=other_company.pk)
    )
    response = admin_client.post(f"/admin/accounts/{model}/{target.pk}/change/", form)
    assert response.status_code == 200
    assert f"The company of a {model} cannot be changed." in response.content.decode()
    target.refresh_from_db()
    assert target.company == team.company
    assert not AuditEntry.objects.exists()


def test_change_is_undone_when_the_audit_entry_cannot_be_written(
    admin_client: Client, team: Team, admin: User
) -> None:
    form = {"name": "Renamed", "company": team.company_id}
    passwords = {"usable_password": "true", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD}
    with patch("accounts.admin.record", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            admin_client.post(f"/admin/accounts/team/{team.pk}/change/", form)
        with pytest.raises(RuntimeError):
            admin_client.post(f"/admin/accounts/user/{admin.pk}/password/", passwords)
    assert Team.objects.get().name == "Support"
    assert not User.objects.get(pk=admin.pk).check_password(NEW_PASSWORD)


def test_staff_user_of_one_company_cannot_change_another_companys_data(
    client: Client, admin: User, other_team: Team
) -> None:
    admin.is_staff = admin.is_superuser = True
    admin.save()
    client.force_login(admin)
    form = {"name": "Renamed", "company": other_team.company_id}
    with pytest.raises(ValueError, match="user of the company"):
        client.post(f"/admin/accounts/team/{other_team.pk}/change/", form)
    assert Team.objects.get(pk=other_team.pk).name == "Other team"
