from decimal import Decimal

import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from accounts.models import Company, Role, User
from agents.models import Agent
from approvals.models import Approval, Status
from approvals.services import resolve
from audit.models import AuditEntry
from limits.services import Decision, set_limit
from tests.approvals.conftest import make_approval
from tests.conftest import make_user

PAGES = ["/approvals/", "/approvals/{approval}/approve/", "/approvals/{approval}/reject/"]
DECISION_PAGES = PAGES[1:]


@pytest.fixture
def page(request: pytest.FixtureRequest, approval: Approval) -> str:
    """Fill the approval ID into a page path given by `parametrize`."""
    path: str = request.param
    return path.format(approval=approval.pk)


@pytest.mark.parametrize("page", PAGES, indirect=True)
def test_logged_out_user_is_sent_to_login(client: Client, page: str) -> None:
    response = client.post(page)
    assert response.status_code == 302
    assert response.headers["Location"] == f"/login/?next={page}"
    assert Approval.objects.get().status == Status.PENDING


@pytest.mark.parametrize("page", PAGES, indirect=True)
def test_user_without_a_company_is_rejected(client: Client, page: str) -> None:
    client.force_login(make_user(None, Role.ADMIN))
    assert client.post(page).status_code == 403


@pytest.mark.parametrize("page", PAGES, indirect=True)
def test_viewer_cannot_open_the_inbox_or_decide(
    client: Client, company: Company, page: str
) -> None:
    client.force_login(make_user(company, Role.VIEWER))
    assert client.post(page).status_code == 403
    assert client.get("/approvals/").status_code == 403
    assert Approval.objects.get().status == Status.PENDING
    assert not AuditEntry.objects.exists()


@pytest.mark.parametrize(
    ("role", "shown"), [(Role.ADMIN, True), (Role.APPROVER, True), (Role.VIEWER, False)]
)
def test_only_admins_and_approvers_see_the_inbox_link(
    client: Client, company: Company, role: Role, shown: bool
) -> None:
    client.force_login(make_user(company, role))
    assert ('"/approvals/"' in client.get("/agents/").content.decode()) is shown


@pytest.mark.parametrize("role", [Role.ADMIN, Role.APPROVER])
def test_inbox_shows_only_pending_approvals_of_the_own_company(
    client: Client, agent: Agent, approval: Approval, other_approval: Approval, role: Role
) -> None:
    decided = make_approval(agent)
    resolve(decided, Status.REJECTED, make_user(agent.company, Role.ADMIN))
    client.force_login(make_user(agent.company, role))
    assert list(client.get("/approvals/").context["object_list"]) == [approval]


def test_inbox_shows_the_reason_of_each_approval(
    client: Client, agent: Agent, approver: User
) -> None:
    for reason in (Decision.OVER_LIMIT, Decision.NO_LIMIT, Decision.WRONG_CURRENCY):
        approval = make_approval(agent)
        approval.reason = reason
        approval.save()
    client.force_login(approver)
    page = client.get("/approvals/").content.decode()
    for text in ("Over the limit", "No limit set", "Wrong currency", "150.00 USD", "Order checker"):
        assert f"<td>{text}</td>" in page


def test_order_text_is_escaped_on_the_page(client: Client, approval: Approval, admin: User) -> None:
    approval.order_ref = "<script>alert(1)</script>"
    approval.save()
    client.force_login(admin)
    page = client.get("/approvals/").content.decode()
    assert "<script>" not in page
    assert "&lt;script&gt;" in page


def test_approve_button_is_shown_only_when_the_user_may_approve(
    client: Client, agent: Agent, approval: Approval, approver: User, admin: User
) -> None:
    set_limit(approver, Decimal(200), admin)
    too_large = make_approval(agent, "200.01")
    client.force_login(approver)
    page = client.get("/approvals/").content.decode()
    assert f'"/approvals/{approval.pk}/approve/"' in page
    assert f'"/approvals/{too_large.pk}/approve/"' not in page
    assert f'"/approvals/{too_large.pk}/reject/"' in page
    client.force_login(admin)
    assert f'"/approvals/{too_large.pk}/approve/"' in client.get("/approvals/").content.decode()


@pytest.mark.parametrize(
    ("decision", "status"), [("approve", Status.APPROVED), ("reject", Status.REJECTED)]
)
def test_admin_decides_and_it_is_recorded(
    client: Client, approval: Approval, admin: User, decision: str, status: Status
) -> None:
    client.force_login(admin)
    response = client.post(f"/approvals/{approval.pk}/{decision}/")
    assert response.headers["Location"] == "/approvals/"
    assert Approval.objects.get().status == status
    entry = AuditEntry.objects.get()
    assert (entry.actor, entry.action, entry.target_id) == (admin, status, approval.pk)


def test_approver_approves_within_their_own_limit(
    client: Client, approval: Approval, approver: User, admin: User
) -> None:
    set_limit(approver, Decimal(150), admin)
    client.force_login(approver)
    assert client.post(f"/approvals/{approval.pk}/approve/").status_code == 302
    assert Approval.objects.get().status == Status.APPROVED
    assert AuditEntry.objects.latest("pk").actor == approver


def test_approver_cannot_approve_above_their_own_limit_but_can_reject(
    client: Client, approval: Approval, approver: User, admin: User
) -> None:
    set_limit(approver, Decimal("149.99"), admin)
    set_limit(approval.agent, Decimal(1000), admin)
    client.force_login(approver)
    assert client.post(f"/approvals/{approval.pk}/approve/").status_code == 403
    assert Approval.objects.get().status == Status.PENDING
    assert client.post(f"/approvals/{approval.pk}/reject/").status_code == 302
    assert Approval.objects.get().status == Status.REJECTED


def test_approver_with_no_limit_of_their_own_cannot_approve_on_the_page(
    client: Client, approval: Approval, approver: User, admin: User
) -> None:
    set_limit(approval.company, Decimal(1000), admin)  # the lookup fallback would cover the order
    client.force_login(approver)
    assert client.post(f"/approvals/{approval.pk}/approve/").status_code == 403
    assert Approval.objects.get().status == Status.PENDING


@pytest.mark.parametrize("second", ["approve", "reject"])
def test_second_decision_on_the_page_is_refused(
    client: Client, approval: Approval, admin: User, second: str
) -> None:
    client.force_login(admin)
    client.post(f"/approvals/{approval.pk}/approve/")
    response = client.post(f"/approvals/{approval.pk}/{second}/")
    assert response.status_code == 409
    assert "already approved" in response.content.decode()
    assert Approval.objects.get().status == Status.APPROVED
    assert AuditEntry.objects.count() == 1


@pytest.mark.parametrize("path", DECISION_PAGES)
def test_other_companys_approval_cannot_be_decided(
    client: Client, admin: User, other_approval: Approval, path: str
) -> None:
    client.force_login(admin)
    assert client.post(path.format(approval=other_approval.pk)).status_code == 404
    assert Approval.objects.get().status == Status.PENDING
    assert not AuditEntry.objects.exists()


@pytest.mark.parametrize("page", DECISION_PAGES, indirect=True)
def test_decision_needs_a_post_request(client: Client, admin: User, page: str) -> None:
    client.force_login(admin)
    assert client.get(page).status_code == 405
    assert Approval.objects.get().status == Status.PENDING


def test_unknown_approval_is_not_found(client: Client, admin: User, approval: Approval) -> None:
    client.force_login(admin)
    assert client.post(f"/approvals/{approval.pk + 1}/approve/").status_code == 404


def test_inbox_loads_agents_without_extra_queries(
    client: Client,
    agent: Agent,
    admin: User,
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    for _ in range(3):
        make_approval(agent)
    client.force_login(admin)
    with django_assert_num_queries(5):  # session, user, company, count, approvals with agents
        response = client.get("/approvals/")
    assert response.content.decode().count("<td>Order checker</td>") == 3
