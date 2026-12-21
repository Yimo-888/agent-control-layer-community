import pytest
from django.contrib.auth.models import AnonymousUser

from accounts.forms import MemberForm, TeamForm
from accounts.models import Role, Team, User
from audit.models import AuditEntry
from audit.services import form_changes, record, save_change
from tests.conftest import make_user


def test_record_stores_who_did_what_to_which_object(admin: User, team: Team) -> None:
    changes = {"name": {"from": "", "to": "Support"}}
    record(company=team.company, actor=admin, action="created", target=team, changes=changes)
    entry = AuditEntry.objects.get()
    assert (entry.company, entry.actor, entry.action) == (team.company, admin, "created")
    assert (entry.target_type, entry.target_id, entry.target_label) == (
        "accounts.team",
        team.pk,
        "Support",
    )
    assert entry.changes == changes
    assert entry.created_at is not None
    assert str(entry) == "created Support"


def test_record_accepts_a_system_action_without_changes(team: Team) -> None:
    entry = record(company=team.company, actor=None, action="paused", target=team)
    assert entry.actor is None
    assert entry.changes == {}


def test_record_shortens_a_long_label(team: Team) -> None:
    team.name = "x" * 250
    assert (
        len(record(company=team.company, actor=None, action="a", target=team).target_label) == 200
    )


def test_record_refuses_an_actor_from_another_company(team: Team, other_admin: User) -> None:
    with pytest.raises(ValueError, match="user of the company"):
        record(company=team.company, actor=other_admin, action="created", target=team)
    assert not AuditEntry.objects.exists()


def test_record_accepts_platform_staff_as_the_actor(team: Team, admin_user: User) -> None:
    entry = record(company=team.company, actor=admin_user, action="updated", target=team)
    assert entry.actor == admin_user


def test_record_refuses_a_user_without_a_company_who_is_not_staff(team: Team) -> None:
    with pytest.raises(ValueError, match="platform staff"):
        record(company=team.company, actor=make_user(None), action="created", target=team)


def test_record_refuses_a_logged_out_actor(team: Team) -> None:
    with pytest.raises(ValueError, match="user of the company"):
        record(company=team.company, actor=AnonymousUser(), action="created", target=team)


def test_form_changes_lists_old_and_new_values(team: Team) -> None:
    form = TeamForm({"name": "Customer care"}, instance=team)
    assert form.is_valid()
    assert form_changes(form) == {"name": {"from": "Support", "to": "Customer care"}}


def test_form_changes_stores_a_related_object_by_id(admin: User, team: Team) -> None:
    form = MemberForm({"role": Role.ADMIN, "team": team.pk, "is_active": "on"}, instance=admin)
    assert form.is_valid()
    assert form_changes(form) == {"team": {"from": None, "to": team.pk}}


def test_form_changes_is_empty_when_nothing_changed(team: Team) -> None:
    form = TeamForm({"name": team.name}, instance=team)
    assert form.is_valid()
    assert form_changes(form) == {}


def test_save_change_stores_the_new_value_and_records_it(admin: User, team: Team) -> None:
    save_change(team, "name", "Sales", company=team.company, actor=admin, action="renamed")
    assert Team.objects.get().name == "Sales"
    entry = AuditEntry.objects.get()
    assert (entry.actor, entry.action, entry.target_label) == (admin, "renamed", "Sales")
    assert entry.changes == {"name": {"from": "Support", "to": "Sales"}}


def test_save_change_does_nothing_when_the_value_is_already_set(admin: User, team: Team) -> None:
    save_change(team, "name", "Support", company=team.company, actor=admin, action="renamed")
    assert not AuditEntry.objects.exists()


def test_save_change_is_undone_when_the_entry_is_refused(team: Team, other_admin: User) -> None:
    with pytest.raises(ValueError, match="user of the company"):
        save_change(team, "name", "Sales", company=team.company, actor=other_admin, action="x")
    assert Team.objects.get().name == "Support"
