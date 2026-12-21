import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from accounts.models import Company, Role, Team, User
from agents.models import Agent, Status
from agents.services import AgentNotRunnableError, runnable_agent
from audit.models import AuditEntry
from tests.conftest import make_user

PAGES = ["/agents/", "/agents/add/", "/agents/{agent}/"]
ADMIN_PAGES = ["/agents/add/", "/agents/{agent}/", "/agents/{agent}/resume/"]


@pytest.fixture
def page(request: pytest.FixtureRequest, agent: Agent) -> str:
    """Fill the agent ID into a page path given by `parametrize`."""
    path: str = request.param
    return path.format(agent=agent.pk)


@pytest.mark.parametrize("page", PAGES, indirect=True)
def test_logged_out_user_is_sent_to_login(client: Client, page: str) -> None:
    response = client.get(page)
    assert response.status_code == 302
    assert response.headers["Location"] == f"/login/?next={page}"


@pytest.mark.parametrize(
    "page", ["/agents/{agent}/pause/", "/agents/{agent}/resume/"], indirect=True
)
def test_logged_out_user_cannot_pause_or_resume(client: Client, agent: Agent, page: str) -> None:
    assert client.post(page).status_code == 302
    assert Agent.objects.get().status == Status.ACTIVE


@pytest.mark.parametrize("page", PAGES, indirect=True)
def test_user_without_a_company_is_rejected(client: Client, page: str) -> None:
    client.force_login(make_user(None, Role.ADMIN))
    assert client.get(page).status_code == 403


@pytest.mark.parametrize("role", Role)
def test_every_role_can_read_the_list(client: Client, company: Company, role: Role) -> None:
    client.force_login(make_user(company, role))
    assert client.get("/agents/").status_code == 200


@pytest.mark.parametrize("role", [Role.APPROVER, Role.VIEWER])
@pytest.mark.parametrize("page", ADMIN_PAGES, indirect=True)
def test_only_an_admin_can_change(
    client: Client, company: Company, agent: Agent, role: Role, page: str
) -> None:
    client.force_login(make_user(company, role))
    assert client.post(page, {"name": "Changed"}).status_code == 403
    stored = Agent.objects.get()
    assert (stored.name, stored.status) == ("Order checker", Status.ACTIVE)
    assert not AuditEntry.objects.exists()


def test_viewer_cannot_pause(client: Client, company: Company, agent: Agent) -> None:
    client.force_login(make_user(company, Role.VIEWER))
    assert client.post(f"/agents/{agent.pk}/pause/").status_code == 403
    assert Agent.objects.get().status == Status.ACTIVE
    assert not AuditEntry.objects.exists()


def test_approver_pauses_an_agent_but_cannot_resume_it(
    client: Client, company: Company, agent: Agent
) -> None:
    approver = make_user(company, Role.APPROVER)
    client.force_login(approver)
    assert client.post(f"/agents/{agent.pk}/pause/").headers["Location"] == "/agents/"
    assert client.post(f"/agents/{agent.pk}/resume/").status_code == 403
    assert Agent.objects.get().status == Status.PAUSED
    entry = AuditEntry.objects.get()
    assert (entry.actor, entry.action) == (approver, "paused")


@pytest.mark.parametrize(
    ("role", "edit", "pause"),
    [(Role.ADMIN, True, True), (Role.APPROVER, False, True), (Role.VIEWER, False, False)],
)
def test_each_role_sees_only_the_links_and_buttons_it_may_use(
    client: Client, company: Company, agent: Agent, role: Role, edit: bool, pause: bool
) -> None:
    paused = Agent.objects.create(company=company, name="Paused agent")
    client.force_login(make_user(company, role))
    page = client.get("/agents/").content.decode()
    for link in ("/agents/add/", f"/agents/{agent.pk}/", f"/agents/{paused.pk}/resume/"):
        assert (f'"{link}"' in page) is edit
    assert (f'"/agents/{agent.pk}/pause/"' in page) is pause


def test_list_shows_only_own_agents(
    client: Client, admin: User, agent: Agent, other_agent: Agent
) -> None:
    client.force_login(admin)
    assert list(client.get("/agents/").context["object_list"]) == [agent]


@pytest.mark.parametrize(
    "path", ["/agents/{agent}/", "/agents/{agent}/pause/", "/agents/{agent}/resume/"]
)
def test_other_companys_agent_cannot_be_changed(
    client: Client, admin: User, other_agent: Agent, path: str
) -> None:
    client.force_login(admin)
    response = client.post(path.format(agent=other_agent.pk), {"name": "Taken over"})
    assert response.status_code == 404
    stored = Agent.objects.get()
    assert (stored.name, stored.status) == ("Other agent", Status.ACTIVE)
    assert not AuditEntry.objects.exists()


def test_other_companys_agent_cannot_be_opened(
    client: Client, admin: User, other_agent: Agent
) -> None:
    client.force_login(admin)
    assert client.get(f"/agents/{other_agent.pk}/").status_code == 404


def test_admin_adds_a_paused_agent_to_own_company_and_it_is_recorded(
    client: Client, admin: User, team: Team, other_company: Company
) -> None:
    client.force_login(admin)
    form = {"name": "Refund helper", "description": "Checks refunds", "team": team.pk}
    response = client.post("/agents/add/", {**form, "company": other_company.pk})
    assert response.headers["Location"] == "/agents/"
    agent = Agent.objects.get()
    assert (agent.company, agent.team, agent.status) == (admin.company, team, Status.PAUSED)
    entry = AuditEntry.objects.get()
    assert (entry.actor, entry.action, entry.target_id) == (admin, "created", agent.pk)
    assert entry.changes == {
        "name": {"from": "", "to": "Refund helper"},
        "description": {"from": "", "to": "Checks refunds"},
        "team": {"from": None, "to": team.pk},
    }


def test_admin_edits_an_agent_and_it_is_recorded(client: Client, admin: User, agent: Agent) -> None:
    client.force_login(admin)
    response = client.post(f"/agents/{agent.pk}/", {"name": "Order guard", "description": ""})
    assert response.headers["Location"] == "/agents/"
    assert Agent.objects.get().name == "Order guard"
    entry = AuditEntry.objects.get()
    assert (entry.actor, entry.action, entry.target_label) == (admin, "updated", "Order guard")
    assert entry.changes == {"name": {"from": "Order checker", "to": "Order guard"}}


@pytest.mark.parametrize("name", ["", "x" * 201, "Order checker"], ids=["blank", "long", "taken"])
def test_invalid_agent_name_is_refused(
    client: Client, admin: User, agent: Agent, name: str
) -> None:
    client.force_login(admin)
    response = client.post("/agents/add/", {"name": name})
    assert response.status_code == 200
    assert "name" in response.context["form"].errors
    assert Agent.objects.count() == 1
    assert not AuditEntry.objects.exists()


def test_agent_cannot_get_another_companys_team(
    client: Client, admin: User, agent: Agent, team: Team, other_team: Team
) -> None:
    client.force_login(admin)
    assert list(client.get(f"/agents/{agent.pk}/").context["form"].fields["team"].queryset) == [
        team
    ]
    response = client.post(f"/agents/{agent.pk}/", {"name": agent.name, "team": other_team.pk})
    assert "team" in response.context["form"].errors
    assert Agent.objects.get().team is None


def test_admin_pauses_and_resumes_an_agent_and_both_are_recorded(
    client: Client, admin: User, agent: Agent
) -> None:
    client.force_login(admin)
    assert client.post(f"/agents/{agent.pk}/pause/").headers["Location"] == "/agents/"
    assert Agent.objects.get().status == Status.PAUSED
    assert client.post(f"/agents/{agent.pk}/resume/").headers["Location"] == "/agents/"
    assert Agent.objects.get().status == Status.ACTIVE
    entries = AuditEntry.objects.order_by("pk")
    assert [(entry.actor, entry.action) for entry in entries] == [
        (admin, "paused"),
        (admin, "resumed"),
    ]


def test_pausing_on_the_page_stops_new_runs_right_away(
    client: Client, admin: User, agent: Agent
) -> None:
    client.force_login(admin)
    client.post(f"/agents/{agent.pk}/pause/")
    with pytest.raises(AgentNotRunnableError):
        runnable_agent(agent.company, agent.pk)


def test_pause_needs_a_post_request(client: Client, admin: User, agent: Agent) -> None:
    client.force_login(admin)
    assert client.get(f"/agents/{agent.pk}/pause/").status_code == 405
    assert Agent.objects.get().status == Status.ACTIVE


def test_list_loads_teams_without_extra_queries(
    client: Client,
    company: Company,
    admin: User,
    team: Team,
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    for name in ("First", "Second"):
        Agent.objects.create(company=company, name=name, team=team)
    client.force_login(admin)
    with django_assert_num_queries(4):  # session, user, company, agents with teams
        response = client.get("/agents/")
    assert response.content.decode().count("<td>Support</td>") == 2
