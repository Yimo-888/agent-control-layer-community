"""Every team and member change leaves an audit entry, saved together with the change."""

from unittest.mock import patch

import pytest
from django.test import Client

from accounts.models import Company, Role, Team, User
from audit.models import AuditEntry
from tests.conftest import make_user


def test_adding_a_team_is_recorded(client: Client, admin: User) -> None:
    client.force_login(admin)
    client.post("/teams/add/", {"name": "Returns"})
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (admin.company, admin, "created")
    assert (entry.target_type, entry.target_id) == ("accounts.team", Team.objects.get().pk)
    assert entry.changes == {"name": {"from": "", "to": "Returns"}}


def test_renaming_a_team_is_recorded(client: Client, admin: User, team: Team) -> None:
    client.force_login(admin)
    client.post(f"/teams/{team.pk}/", {"name": "Customer care"})
    entry = AuditEntry.objects.get()
    assert (entry.action, entry.target_label) == ("updated", "Customer care")
    assert entry.changes == {"name": {"from": "Support", "to": "Customer care"}}


def test_changing_a_member_is_recorded(
    client: Client, company: Company, admin: User, team: Team
) -> None:
    member = make_user(company)
    client.force_login(admin)
    client.post(
        f"/members/{member.pk}/", {"role": Role.APPROVER, "team": team.pk, "is_active": "on"}
    )
    entry = AuditEntry.objects.get()
    assert (entry.actor, entry.action, entry.target_id) == (admin, "updated", member.pk)
    assert entry.changes == {
        "role": {"from": "viewer", "to": "approver"},
        "team": {"from": None, "to": team.pk},
    }


@pytest.mark.parametrize("name", ["", "Support"], ids=["invalid", "unchanged"])
def test_nothing_is_recorded_when_nothing_changes(
    client: Client, admin: User, team: Team, name: str
) -> None:
    client.force_login(admin)
    client.post(f"/teams/{team.pk}/", {"name": name})
    assert not AuditEntry.objects.exists()


def test_refused_duplicate_team_name_is_not_recorded(
    client: Client, admin: User, team: Team
) -> None:
    client.force_login(admin)
    client.post("/teams/add/", {"name": team.name})
    assert not AuditEntry.objects.exists()


def test_change_is_undone_when_the_audit_entry_cannot_be_written(
    client: Client, admin: User, team: Team
) -> None:
    client.force_login(admin)
    client.raise_request_exception = False
    with patch("accounts.views.record", side_effect=RuntimeError):
        response = client.post(f"/teams/{team.pk}/", {"name": "Customer care"})
    assert response.status_code == 500
    team.refresh_from_db()
    assert team.name == "Support"
