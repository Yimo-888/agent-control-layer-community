from decimal import Decimal
from unittest.mock import patch

import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from accounts.models import Company, Role, Team, User
from agents.models import Agent, Status
from agents.services import set_status
from audit.models import AuditEntry
from limits.services import Holder, set_limit
from tests.conftest import make_user


@pytest.fixture
def agent(agent: Agent, team: Team) -> Agent:
    """Put the shared agent in a team, so the screen has every level."""
    agent.team = team
    agent.save()
    return agent


@pytest.fixture
def holders(agent: Agent, team: Team, approver: User) -> dict[str, Holder]:
    """Return what the screen can change, by level name."""
    return {"Company": agent.company, "Team": team, "Agent": agent, "Person": approver}


def url(agent: Agent) -> str:
    return f"/agents/{agent.pk}/limits/"


def key(holder: Holder) -> str:
    return f"{holder._meta.label_lower}-{holder.pk}"


def stored_limit(holder: Holder) -> Decimal | None:
    return type(holder)._default_manager.get(pk=holder.pk).order_limit


def test_screen_shows_each_level_with_its_limit(
    client: Client, agent: Agent, admin: User, holders: dict[str, Holder]
) -> None:
    set_limit(holders["Company"], Decimal(500), admin)
    set_limit(holders["Team"], Decimal(300), admin)
    set_limit(holders["Person"], Decimal(200), admin)
    client.force_login(admin)
    response = client.get(url(agent))
    assert response.status_code == 200
    rows = [(level, str(holder), holder.order_limit) for level, holder in response.context["rows"]]
    assert rows == [
        ("Company", "Example Co", Decimal("500.00")),
        ("Team", "Support", Decimal("300.00")),
        ("Agent", "Order checker", None),
        ("Person", str(holders["Person"]), Decimal("200.00")),
    ]
    page = response.content.decode()
    for text in ("500.00", "300.00", "Not set", "200.00", "Approval limit"):
        assert text in page


def test_agent_without_a_team_has_no_team_level_and_only_active_approvers_are_listed(
    client: Client, agent: Agent, admin: User, approver: User
) -> None:
    agent.team = None
    agent.save()
    former = make_user(agent.company, Role.APPROVER)
    former.is_active = False
    former.save()
    client.force_login(admin)
    rows = client.get(url(agent)).context["rows"]
    assert rows == [("Company", agent.company), ("Agent", agent), ("Person", approver)]


@pytest.mark.parametrize(
    ("level", "text"),
    [
        ("Agent", "100.00 USD. Set on the agent itself. Orders above 100.00 USD go to approval."),
        ("Team", "100.00 USD. Inherited from Team: Support."),
        ("Company", "100.00 USD. Inherited from Company: Example Co."),
        (None, "No limit is set. Every order goes to approval."),
    ],
)
def test_screen_shows_the_effective_limit_and_where_it_comes_from(
    client: Client,
    agent: Agent,
    admin: User,
    holders: dict[str, Holder],
    level: str | None,
    text: str,
) -> None:
    set_limit(
        holders["Person"], Decimal(999), admin
    )  # an approval limit is never the effective limit
    if level:
        set_limit(holders[level], Decimal(100), admin)
    client.force_login(admin)
    page = client.get(url(agent)).content.decode()
    assert text in page
    assert page.count("In effect for Order checker") == (1 if level else 0)


def test_effective_limit_on_the_screen_comes_from_limit_for(
    client: Client, agent: Agent, admin: User, team: Team
) -> None:
    client.force_login(admin)
    with patch("limits.views.limit_for", return_value=(Decimal("777.00"), team)) as lookup:
        page = client.get(url(agent)).content.decode()
    lookup.assert_called_once_with(agent)
    assert "777.00 USD. Inherited from Team: Support." in page


def test_screen_shows_the_companys_latest_limit_changes_from_the_audit_log(
    client: Client,
    agent: Agent,
    admin: User,
    team: Team,
    other_team: Team,
    other_admin: User,
) -> None:
    set_limit(team, Decimal(250), admin)
    set_limit(team, Decimal(300), admin)
    set_limit(other_team, Decimal(900), other_admin)
    client.force_login(admin)
    response = client.get(url(agent))
    assert [entry for _, entry in response.context["changes"]] == list(
        AuditEntry.objects.filter(company=agent.company, action="limit changed")
    )
    page = response.content.decode()
    assert f"{admin} changed Team: Support from 250.00 to 300.00" in page
    assert f"{admin} changed Team: Support from not set to 250.00" in page
    assert "Other team" not in page
    assert "900.00" not in page


def test_only_the_ten_latest_limit_changes_are_shown_and_no_other_audit_entries(
    client: Client, agent: Agent, admin: User
) -> None:
    for amount in range(1, 12):
        set_limit(agent, Decimal(amount), admin)
    set_status(agent, Status.PAUSED, admin)
    client.force_login(admin)
    changes = client.get(url(agent)).context["changes"]
    assert [entry.action for _, entry in changes] == ["limit changed"] * 10
    assert [entry.changes["order_limit"]["to"] for _, entry in changes] == [
        f"{amount}.00" for amount in range(11, 1, -1)
    ]


def test_screen_says_that_no_limit_has_been_changed_yet(
    client: Client, agent: Agent, admin: User
) -> None:
    client.force_login(admin)
    assert "No limit has been changed yet." in client.get(url(agent)).content.decode()


@pytest.mark.parametrize("level", ["Company", "Team", "Agent", "Person"])
def test_admin_changes_the_limit_of_each_level_and_it_is_recorded(
    client: Client, agent: Agent, admin: User, holders: dict[str, Holder], level: str
) -> None:
    holder = holders[level]
    client.force_login(admin)
    response = client.post(url(agent), {"level": key(holder), "order_limit": "250.50"})
    assert (response.status_code, response.headers["Location"]) == (302, url(agent))
    assert stored_limit(holder) == Decimal("250.50")
    entry = AuditEntry.objects.get(action="limit changed")
    assert (entry.actor, entry.target_type, entry.target_id) == (
        admin,
        holder._meta.label_lower,
        holder.pk,
    )
    assert entry.changes == {"order_limit": {"from": None, "to": "250.50"}}


def test_a_limit_is_changed_through_set_limit_and_in_no_other_way(
    client: Client, agent: Agent, admin: User, team: Team
) -> None:
    client.force_login(admin)
    with patch("limits.views.set_limit") as change:
        client.post(url(agent), {"level": key(team), "order_limit": "250"})
    change.assert_called_once_with(team, Decimal(250), admin)
    assert stored_limit(team) is None
    assert not AuditEntry.objects.exists()


@pytest.mark.parametrize(
    "form",
    [{"order_limit": ""}, {"order_limit": "300", "reset": "1"}, {"reset": "1"}],
    ids=["empty amount", "reset button with an amount", "reset button alone"],
)
def test_empty_amount_or_the_reset_button_removes_the_limit(
    client: Client, agent: Agent, admin: User, form: dict[str, str]
) -> None:
    set_limit(agent, Decimal(100), admin)
    client.force_login(admin)
    assert client.post(url(agent), {"level": key(agent), **form}).status_code == 302
    assert stored_limit(agent) is None
    assert AuditEntry.objects.latest("pk").changes == {
        "order_limit": {"from": "100.00", "to": None}
    }


@pytest.mark.parametrize(
    "amount",
    ["0", "-1", "1.005", "10000000000", "abc"],
    ids=["zero", "negative", "three decimal places", "too large", "text"],
)
def test_invalid_amount_shows_an_error_and_changes_nothing(
    client: Client, agent: Agent, admin: User, amount: str
) -> None:
    set_limit(agent, Decimal(100), admin)
    client.force_login(admin)
    response = client.post(url(agent), {"level": key(agent), "order_limit": amount})
    assert response.status_code == 200
    assert "order_limit" in response.context["form"].errors
    assert stored_limit(agent) == Decimal(100)
    assert AuditEntry.objects.count() == 1


@pytest.mark.parametrize("role", [Role.APPROVER, Role.VIEWER])
def test_only_an_admin_can_open_the_screen_or_change_a_limit(
    client: Client, agent: Agent, role: Role
) -> None:
    client.force_login(make_user(agent.company, role))
    assert client.get(url(agent)).status_code == 403
    form = {"level": key(agent), "order_limit": "250"}
    assert client.post(url(agent), form).status_code == 403
    assert stored_limit(agent) is None


def test_logged_out_user_is_sent_to_login(client: Client, agent: Agent) -> None:
    response = client.post(url(agent), {"level": key(agent), "order_limit": "250"})
    assert response.headers["Location"] == f"/login/?next={url(agent)}"
    assert stored_limit(agent) is None


def test_admin_cannot_open_or_change_another_companys_agent(
    client: Client, admin: User, other_agent: Agent
) -> None:
    client.force_login(admin)
    assert client.get(url(other_agent)).status_code == 404
    form = {"level": key(other_agent), "order_limit": "250"}
    assert client.post(url(other_agent), form).status_code == 404
    assert stored_limit(other_agent) is None


@pytest.mark.parametrize("target", ["other company", "other team", "other agent", "viewer"])
def test_limit_of_something_that_is_not_on_the_screen_cannot_be_changed(
    client: Client,
    agent: Agent,
    admin: User,
    other_company: Company,
    other_team: Team,
    other_agent: Agent,
    target: str,
) -> None:
    targets: dict[str, Holder] = {
        "other company": other_company,
        "other team": other_team,
        "other agent": other_agent,
        "viewer": make_user(agent.company, Role.VIEWER),
    }
    client.force_login(admin)
    response = client.post(url(agent), {"level": key(targets[target]), "order_limit": "250"})
    assert response.status_code == 200
    assert "level" in response.context["form"].errors
    assert stored_limit(targets[target]) is None


def test_screen_is_plain_html_without_the_two_checkboxes(
    client: Client, agent: Agent, admin: User
) -> None:
    client.force_login(admin)
    page = client.get(url(agent)).content.decode()
    for text in ("checkbox", "Send orders above", "Notify the owner", "<script", "onclick"):
        assert text not in page
    assert "Apply limit" in page
    assert "Reset to inherited" in page
    assert page.index("Apply limit") < page.index("Reset to inherited")  # Enter applies


def test_form_starts_on_the_agents_own_level_and_limit(
    client: Client, agent: Agent, admin: User
) -> None:
    set_limit(agent, Decimal(120), admin)
    client.force_login(admin)
    form = client.get(url(agent)).context["form"]
    assert form.initial == {"level": key(agent), "order_limit": Decimal("120.00")}


@pytest.mark.parametrize(("role", "shown"), [(Role.ADMIN, True), (Role.APPROVER, False)])
def test_only_an_admin_sees_the_link_to_the_screen_in_the_agent_list(
    client: Client, agent: Agent, role: Role, shown: bool
) -> None:
    client.force_login(make_user(agent.company, role))
    assert (f'href="{url(agent)}"' in client.get("/agents/").content.decode()) is shown


def test_screen_loads_with_six_queries(
    client: Client,
    agent: Agent,
    admin: User,
    approver: User,
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    set_limit(agent, Decimal(100), admin)
    make_user(agent.company, Role.APPROVER)
    client.force_login(admin)
    # session, user, company, agent with team and company, approvers, limit changes with actors
    with django_assert_num_queries(6):
        assert client.get(url(agent)).status_code == 200
