import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from accounts.models import Company, Role, Team, User
from tests.conftest import make_user

READ_PAGES = ["/teams/", "/members/"]
ADMIN_PAGES = ["/teams/add/", "/teams/{team}/", "/members/{member}/"]
PHRASE = "a long phrase for the login test"


@pytest.fixture
def page(request: pytest.FixtureRequest, team: Team, admin: User) -> str:
    """Fill the team and member IDs into a page path given by `parametrize`."""
    path: str = request.param
    return path.format(team=team.pk, member=admin.pk)


@pytest.mark.parametrize(
    ("role", "destination"),
    [(Role.ADMIN, "/dashboard/"), (Role.APPROVER, "/teams/"), (Role.VIEWER, "/teams/")],
)
def test_login_landing_page(client: Client, company: Company, role: Role, destination: str) -> None:
    user = make_user(company, role)
    user.set_password(PHRASE)
    user.save()
    response = client.post("/login/", {"username": user.username, "password": PHRASE})
    assert response.status_code == 302
    assert response.headers["Location"] == destination
    assert client.get(destination).status_code == 200


def test_login_preserves_requested_run_list(client: Client, admin: User) -> None:
    admin.set_password(PHRASE)
    admin.save()
    response = client.post("/login/?next=/runs/", {"username": admin.username, "password": PHRASE})
    assert response.headers["Location"] == "/runs/"


def test_login_with_a_wrong_password_is_refused(client: Client, admin: User) -> None:
    admin.set_password(PHRASE)
    admin.save()
    response = client.post("/login/", {"username": admin.username, "password": "wrong"})
    assert response.status_code == 200
    assert response.context["form"].errors
    assert client.get("/teams/").status_code == 302


def test_logout_ends_the_session(client: Client, admin: User) -> None:
    client.force_login(admin)
    response = client.post("/logout/")
    assert response.headers["Location"] == "/login/"
    assert client.get("/teams/").status_code == 302


@pytest.mark.parametrize("page", READ_PAGES + ADMIN_PAGES, indirect=True)
def test_logged_out_user_is_sent_to_login(client: Client, page: str) -> None:
    response = client.get(page)
    assert response.status_code == 302
    assert response.headers["Location"] == f"/login/?next={page}"


@pytest.mark.parametrize("page", READ_PAGES + ADMIN_PAGES, indirect=True)
def test_user_without_a_company_is_rejected(client: Client, page: str) -> None:
    client.force_login(make_user(None, Role.ADMIN))
    assert client.get(page).status_code == 403


@pytest.mark.parametrize("page", READ_PAGES + ADMIN_PAGES, indirect=True)
def test_deactivated_member_is_logged_out(client: Client, company: Company, page: str) -> None:
    member = make_user(company)
    client.force_login(member)
    member.is_active = False
    member.save()
    assert client.get(page).status_code == 302


@pytest.mark.parametrize("role", Role)
@pytest.mark.parametrize("path", READ_PAGES)
def test_every_role_can_read(client: Client, company: Company, role: Role, path: str) -> None:
    client.force_login(make_user(company, role))
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("role", [Role.APPROVER, Role.VIEWER])
@pytest.mark.parametrize("page", ADMIN_PAGES, indirect=True)
def test_only_an_admin_can_change(
    client: Client, company: Company, admin: User, team: Team, role: Role, page: str
) -> None:
    client.force_login(make_user(company, role))
    assert client.get(page).status_code == 403
    assert client.post(page, {"name": "Changed", "role": Role.VIEWER}).status_code == 403
    assert list(Team.objects.values_list("name", flat=True)) == ["Support"]
    admin.refresh_from_db()
    assert admin.role == Role.ADMIN


def test_admin_adds_a_team_to_own_company(client: Client, admin: User) -> None:
    client.force_login(admin)
    response = client.post("/teams/add/", {"name": "Returns"})
    assert response.headers["Location"] == "/teams/"
    assert Team.objects.get(name="Returns").company == admin.company


def test_admin_can_reuse_a_team_name_from_another_company(
    client: Client, admin: User, other_team: Team
) -> None:
    client.force_login(admin)
    client.post("/teams/add/", {"name": other_team.name})
    assert Team.objects.filter(name=other_team.name).count() == 2


@pytest.mark.parametrize("name", ["", "x" * 201])
def test_invalid_team_name_is_refused(client: Client, admin: User, team: Team, name: str) -> None:
    client.force_login(admin)
    response = client.post("/teams/add/", {"name": name})
    assert response.status_code == 200
    assert "name" in response.context["form"].errors
    assert Team.objects.count() == 1


def test_duplicate_team_name_shows_a_form_message(client: Client, admin: User, team: Team) -> None:
    Team.objects.create(company=team.company, name="Returns")
    client.force_login(admin)
    for path in ("/teams/add/", f"/teams/{team.pk}/"):
        response = client.post(path, {"name": "Returns"})
        assert response.status_code == 200
        assert response.context["form"].errors["name"] == [
            "This name is already used in your company."
        ]
    assert sorted(Team.objects.values_list("name", flat=True)) == ["Returns", "Support"]


def test_admin_renames_a_team(client: Client, admin: User, team: Team) -> None:
    client.force_login(admin)
    response = client.post(f"/teams/{team.pk}/", {"name": "Customer care"})
    assert response.headers["Location"] == "/teams/"
    team.refresh_from_db()
    assert team.name == "Customer care"


def test_team_can_be_saved_without_changing_its_name(
    client: Client, admin: User, team: Team
) -> None:
    client.force_login(admin)
    assert client.post(f"/teams/{team.pk}/", {"name": team.name}).status_code == 302


def test_admin_changes_a_members_role_and_team(
    client: Client, company: Company, admin: User, team: Team
) -> None:
    member = make_user(company)
    client.force_login(admin)
    response = client.post(
        f"/members/{member.pk}/", {"role": Role.APPROVER, "team": team.pk, "is_active": "on"}
    )
    assert response.headers["Location"] == "/members/"
    member.refresh_from_db()
    assert (member.role, member.team, member.is_active) == (Role.APPROVER, team, True)


@pytest.mark.parametrize("change", [{"role": Role.VIEWER, "is_active": "on"}, {"role": Role.ADMIN}])
def test_last_active_admin_cannot_be_demoted_or_deactivated(
    client: Client, admin: User, change: dict[str, str]
) -> None:
    client.force_login(admin)
    response = client.post(f"/members/{admin.pk}/", change)
    assert response.status_code == 200
    assert "at least one active admin" in str(response.context["form"].non_field_errors())
    admin.refresh_from_db()
    assert (admin.role, admin.is_active) == (Role.ADMIN, True)


def test_admin_can_step_down_when_another_active_admin_exists(
    client: Client, company: Company, admin: User
) -> None:
    make_user(company, Role.ADMIN)
    client.force_login(admin)
    response = client.post(f"/members/{admin.pk}/", {"role": Role.VIEWER, "is_active": "on"})
    assert response.status_code == 302
    admin.refresh_from_db()
    assert admin.role == Role.VIEWER


@pytest.mark.parametrize(
    ("role", "shown"), [(Role.ADMIN, True), (Role.APPROVER, False), (Role.VIEWER, False)]
)
def test_only_an_admin_sees_add_and_edit_links(
    client: Client, company: Company, team: Team, role: Role, shown: bool
) -> None:
    user = make_user(company, role)
    client.force_login(user)
    teams = client.get("/teams/").content.decode()
    members = client.get("/members/").content.decode()
    assert ('href="/teams/add/"' in teams) is shown
    assert (f'href="/teams/{team.pk}/"' in teams) is shown
    assert (f'href="/members/{user.pk}/"' in members) is shown


def test_invalid_role_is_refused(client: Client, company: Company, admin: User) -> None:
    member = make_user(company)
    client.force_login(admin)
    response = client.post(f"/members/{member.pk}/", {"role": "owner", "is_active": "on"})
    assert response.status_code == 200
    assert "role" in response.context["form"].errors
    member.refresh_from_db()
    assert member.role == Role.VIEWER


def test_member_list_loads_teams_without_extra_queries(
    client: Client,
    company: Company,
    admin: User,
    team: Team,
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    for role in (Role.APPROVER, Role.VIEWER):
        member = make_user(company, role)
        member.team = team
        member.save()
    client.force_login(admin)
    with django_assert_num_queries(4):  # session, user, company, members with teams
        response = client.get("/members/")
    assert response.content.decode().count("Support") == 2


def test_platform_staff_set_company_and_role_in_the_django_admin(
    admin_client: Client, admin: User
) -> None:
    for path in ("/admin/accounts/user/add/", f"/admin/accounts/user/{admin.pk}/change/"):
        assert "id_company" in admin_client.get(path).content.decode()


def test_last_active_admin_cannot_be_removed_in_the_django_admin(
    admin_client: Client, admin: User
) -> None:
    form = {
        "username": admin.username,
        "company": admin.company_id,
        "role": Role.VIEWER,
        "is_active": "on",
        "date_joined_0": "2026-01-01",
        "date_joined_1": "00:00:00",
    }
    response = admin_client.post(f"/admin/accounts/user/{admin.pk}/change/", form)
    assert response.status_code == 200
    assert "at least one active admin" in response.content.decode()
    admin.refresh_from_db()
    assert admin.role == Role.ADMIN
    form["role"] = Role.ADMIN
    assert admin_client.post(f"/admin/accounts/user/{admin.pk}/change/", form).status_code == 302


@pytest.mark.parametrize("model", ["company", "team", "user"])
def test_django_admin_does_not_offer_delete(
    admin_client: Client, admin: User, team: Team, model: str
) -> None:
    pk = {"company": admin.company_id, "team": team.pk, "user": admin.pk}[model]
    base = f"/admin/accounts/{model}/"
    assert "/delete/" not in admin_client.get(f"{base}{pk}/change/").content.decode()
    assert "delete_selected" not in admin_client.get(base).content.decode()
    assert admin_client.post(f"{base}{pk}/delete/", {"post": "yes"}).status_code == 403
    action = {"action": "delete_selected", "_selected_action": pk, "post": "yes"}
    admin_client.post(base, action)
    assert type(admin).objects.filter(pk=admin.pk).exists()
    assert Team.objects.filter(pk=team.pk).exists()


@pytest.mark.parametrize("model", ["company", "team"])
def test_django_admin_cannot_change_an_order_limit(
    admin_client: Client, team: Team, model: str
) -> None:
    target: Company | Team = team.company if model == "company" else team
    form = {"name": "Renamed", "company": team.company_id, "order_limit": "999"}
    response = admin_client.post(f"/admin/accounts/{model}/{target.pk}/change/", form)
    assert response.status_code == 302
    target.refresh_from_db()
    assert (target.name, target.order_limit) == ("Renamed", None)
