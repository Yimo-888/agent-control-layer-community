import pytest
from django.contrib.auth.models import AnonymousUser

from accounts.models import Company, Role
from accounts.services import company_for
from tests.conftest import make_user


@pytest.mark.parametrize("role", Role)
def test_every_role_may_read_its_own_company(company: Company, role: Role) -> None:
    assert company_for(make_user(company, role), admin_only=False) == company


def test_admin_may_do_admin_only_actions(company: Company) -> None:
    assert company_for(make_user(company, Role.ADMIN), admin_only=True) == company


@pytest.mark.parametrize("role", [Role.APPROVER, Role.VIEWER])
def test_other_roles_may_not_do_admin_only_actions(company: Company, role: Role) -> None:
    assert company_for(make_user(company, role), admin_only=True) is None


@pytest.mark.parametrize("admin_only", [False, True])
def test_user_without_a_company_is_rejected(db: None, admin_only: bool) -> None:
    assert company_for(make_user(None, Role.ADMIN), admin_only=admin_only) is None


@pytest.mark.parametrize("admin_only", [False, True])
def test_logged_out_user_is_rejected(admin_only: bool) -> None:
    assert company_for(AnonymousUser(), admin_only=admin_only) is None
