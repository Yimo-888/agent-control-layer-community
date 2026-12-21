"""Proof that one company cannot read or change another company's data."""

from django.test import Client

from accounts.models import Company, Role, Team, User


def test_team_list_shows_only_own_teams(
    client: Client, admin: User, team: Team, other_team: Team
) -> None:
    client.force_login(admin)
    assert list(client.get("/teams/").context["object_list"]) == [team]


def test_member_list_shows_only_own_members(client: Client, admin: User, other_admin: User) -> None:
    client.force_login(admin)
    assert list(client.get("/members/").context["object_list"]) == [admin]


def test_other_companys_team_cannot_be_opened(
    client: Client, admin: User, other_team: Team
) -> None:
    client.force_login(admin)
    assert client.get(f"/teams/{other_team.pk}/").status_code == 404


def test_other_companys_team_cannot_be_renamed(
    client: Client, admin: User, other_team: Team
) -> None:
    client.force_login(admin)
    response = client.post(f"/teams/{other_team.pk}/", {"name": "Taken over"})
    assert response.status_code == 404
    other_team.refresh_from_db()
    assert other_team.name == "Other team"


def test_other_companys_member_cannot_be_opened(
    client: Client, admin: User, other_admin: User
) -> None:
    client.force_login(admin)
    assert client.get(f"/members/{other_admin.pk}/").status_code == 404


def test_other_companys_member_cannot_be_changed(
    client: Client, admin: User, other_admin: User
) -> None:
    client.force_login(admin)
    response = client.post(f"/members/{other_admin.pk}/", {"role": Role.VIEWER})
    assert response.status_code == 404
    other_admin.refresh_from_db()
    assert other_admin.role == Role.ADMIN
    assert other_admin.is_active


def test_new_team_cannot_be_placed_in_another_company(
    client: Client, admin: User, other_company: Company
) -> None:
    client.force_login(admin)
    client.post("/teams/add/", {"name": "Planted", "company": other_company.pk})
    assert Team.objects.get(name="Planted").company == admin.company


def test_member_form_does_not_offer_other_companys_teams(
    client: Client, admin: User, team: Team, other_team: Team
) -> None:
    client.force_login(admin)
    choices = client.get(f"/members/{admin.pk}/").context["form"].fields["team"].queryset
    assert list(choices) == [team]


def test_member_cannot_be_moved_to_another_companys_team(
    client: Client, admin: User, other_team: Team
) -> None:
    client.force_login(admin)
    response = client.post(
        f"/members/{admin.pk}/", {"role": Role.ADMIN, "team": other_team.pk, "is_active": "on"}
    )
    assert "team" in response.context["form"].errors
    admin.refresh_from_db()
    assert admin.team is None


def test_company_admin_cannot_open_the_django_admin(client: Client, admin: User) -> None:
    client.force_login(admin)
    response = client.get("/admin/accounts/user/")
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/admin/login/")
