from collections.abc import Callable

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from accounts.models import BulkUpdateError, Company, Role, Team, User
from tests.conftest import make_user


def test_new_user_gets_the_least_powerful_role(db: None) -> None:
    assert User.objects.create_user("new").role == Role.VIEWER


def test_team_name_is_unique_inside_a_company(team: Team) -> None:
    with pytest.raises(IntegrityError):
        Team.objects.create(company=team.company, name=team.name)


def test_two_companies_can_use_the_same_team_name(team: Team, other_company: Company) -> None:
    Team.objects.create(company=other_company, name=team.name)
    assert Team.objects.filter(name=team.name).count() == 2


def test_user_can_be_saved_with_a_team_of_their_company(admin: User, team: Team) -> None:
    admin.team = team
    admin.save()
    assert User.objects.get(pk=admin.pk).team == team


def test_user_cannot_be_saved_with_a_team_of_another_company(admin: User, other_team: Team) -> None:
    admin.team = other_team
    with pytest.raises(ValidationError, match="must belong to the same company"):
        admin.save()
    assert User.objects.get(pk=admin.pk).team is None


def test_team_cannot_be_saved_into_another_company(team: Team, other_company: Company) -> None:
    company = team.company
    team.company = other_company
    with pytest.raises(ValidationError, match="company of a team cannot be changed"):
        team.save()
    assert Team.objects.get(pk=team.pk).company == company


@pytest.mark.parametrize("leaves", [False, True], ids=["to another company", "to no company"])
def test_user_cannot_be_moved_out_of_their_company(
    approver: User, other_company: Company, leaves: bool
) -> None:
    company = approver.company
    approver.company = None if leaves else other_company
    with pytest.raises(ValidationError, match="company of a user cannot be changed"):
        approver.save()
    assert User.objects.get(pk=approver.pk).company == company


def test_user_without_a_company_can_be_given_one(company: Company) -> None:
    staff = make_user(None)
    staff.company = company
    staff.save()
    assert User.objects.get(pk=staff.pk).company == company


def test_company_with_users_cannot_be_deleted(company: Company) -> None:
    make_user(company)
    with pytest.raises(ProtectedError):
        company.delete()


@pytest.mark.parametrize(
    "change",
    [
        lambda: User.objects.update(company=None),
        lambda: User.objects.bulk_update(list(User.objects.all()), ["company"]),
        lambda: Team.objects.update(name="Changed"),
        lambda: Team.objects.bulk_update(list(Team.objects.all()), ["name"]),
    ],
    ids=["user update", "user bulk_update", "team update", "team bulk_update"],
)
def test_bulk_changes_that_skip_save_are_refused(
    admin: User, team: Team, change: Callable[[], object]
) -> None:
    with pytest.raises(BulkUpdateError), transaction.atomic():
        change()
    assert User.objects.get().company == team.company
    assert Team.objects.get().name == "Support"


@pytest.mark.parametrize("change", [{"role": Role.VIEWER}, {"is_active": False}, {"company": None}])
def test_last_active_admin_cannot_be_removed_by_save(
    company: Company, admin: User, change: dict[str, object]
) -> None:
    for field, value in change.items():
        setattr(admin, field, value)
    with pytest.raises(ValidationError, match="at least one active admin"):
        admin.save()
    stored = User.objects.get(pk=admin.pk)
    assert (stored.role, stored.is_active, stored.company) == (Role.ADMIN, True, company)


def test_admin_can_step_down_when_another_active_admin_exists(admin: User) -> None:
    make_user(admin.company, Role.ADMIN)
    admin.role = Role.VIEWER
    admin.save()
    assert User.objects.get(pk=admin.pk).role == Role.VIEWER


def test_inactive_admins_and_other_companies_do_not_count_as_another_admin(
    admin: User, other_admin: User
) -> None:
    second = make_user(admin.company, Role.ADMIN)
    second.is_active = False
    second.save()
    admin.role = Role.VIEWER
    with pytest.raises(ValidationError, match="at least one active admin"):
        admin.save()
