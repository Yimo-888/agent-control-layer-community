"""Exercise the read-only dashboard through the same company boundary as runs."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.conf import settings
from django.template.loader import render_to_string
from django.test import Client
from django.utils import timezone
from pytest_django import DjangoAssertNumQueries

from accounts.models import Company, Role, User
from agents.models import Agent
from runtime.models import ModelPrice, Run, UsageEvent
from tests.conftest import make_user

NOW = datetime(2027, 1, 15, 12, tzinfo=UTC)
DAY = timedelta(days=1)


@pytest.fixture
def page(client: Client, admin: User, monkeypatch: pytest.MonkeyPatch) -> Client:
    """Keep the clock steady across the week and month queries."""
    client.force_login(admin)
    monkeypatch.setattr("runtime.dashboard.current_time", lambda: NOW)
    return client


def run(
    agent: Agent,
    status: str,
    age: timedelta = timedelta(),
    *,
    started: timedelta | None = None,
    goal: str = "lookup",
) -> Run:
    """Give a run different start and last-activity times when needed."""
    item = Run.objects.create(
        agent=agent,
        company=agent.company,
        trace=uuid4(),
        status=status,
        context={"goal": goal},
        waiting={"tool": "catalog", "code": "http_403"} if status == "waiting" else {},
        usd=6789,
    )
    Run.objects.filter(pk=item.pk).update(updated_at=NOW - age, created_at=NOW - (started or age))
    return item


def call(item: Run, amount: str | None, at: datetime = NOW) -> None:
    """Store costs independently of run totals and any unverified report."""
    price = None
    if amount is not None:
        price, _ = ModelPrice.objects.get_or_create(
            company=item.company, model="example", provider="test", source="admin", input_price=1
        )
    UsageEvent.objects.create(
        run=item,
        company=item.company,
        key=uuid4().hex,
        model="example",
        inputs=2,
        outputs=1,
        occurred_at=at,
        price=price,
        usd=amount,
        pricing_status="priced" if price else "unpriced",
        unverified_cost_usd=12345,
    )


@pytest.mark.parametrize("role", Role)
def test_same_permissions_and_navigation_as_runs(
    client: Client, company: Company, role: Role
) -> None:
    client.force_login(make_user(company, role))
    allowed = role == Role.ADMIN
    expected = 200 if allowed else 403
    assert client.get("/dashboard/").status_code == client.get("/runs/").status_code == expected
    menu = client.get("/teams/").content.decode()
    assert 'href="/teams/" aria-current="page"' in menu
    for path in ("dashboard", "runs", "model-prices", "audit"):
        assert (f'href="/{path}/"' in menu) is allowed
    assert ('href="/approvals/"' in menu) is (role != Role.VIEWER)


def test_login_required_and_no_platform_access(client: Client, db: None) -> None:
    assert client.get("/dashboard/")["Location"] == "/login/?next=/dashboard/"
    client.force_login(make_user(None, Role.ADMIN))
    assert client.get("/dashboard/").status_code == 403


def test_isolation_in_every_section(page: Client, agent: Agent, other_agent: Agent) -> None:
    mine = run(agent, "waiting")
    call(mine, "1.20")
    for status in ("waiting", "running", "failed"):
        foreign = run(other_agent, status, goal="private_goal")
        call(foreign, "456")
        call(foreign, None)
    response = page.get("/dashboard/")
    html = response.content.decode()
    assert "private_goal" not in html and other_agent.name not in html
    assert list(response.context["waiting_runs"]) == [mine]
    assert [item for item, _ in response.context["latest"]] == [mine]
    assert len(response.context["agents"]) == 1
    assert response.context["running"] == response.context["incidents"] == 0
    assert "$1.20" in html and "Unpriced calls" not in html


def test_waiting_order_duration_reason_and_review_target(page: Client, agent: Agent) -> None:
    newer = run(agent, "waiting", DAY, started=8 * DAY)
    older = run(agent, "waiting", 2 * DAY)
    Run.objects.filter(pk=newer.pk).update(
        waiting={"kind": "create_ticket", "reference": str(uuid4()), "category": "access"}
    )
    response = page.get("/dashboard/")
    assert list(response.context["waiting_runs"]) == [older, newer]
    queue = response.content.decode().split('class="metrics"')[0]
    assert queue.index(f"/runs/{older.pk}/") < queue.index(f"/runs/{newer.pk}/")
    assert "2\u00a0days" in queue and "1\u00a0day" in queue
    assert all(
        word in queue for word in ("Review", "catalog", "http_403", "Create ticket", "access")
    )


def test_status_and_start_and_end_windows(page: Client, agent: Agent, company: Company) -> None:
    idle = Agent.objects.create(company=company, name="Unused")
    run(agent, "succeeded", 7 * DAY)
    run(agent, "failed", 7 * DAY)
    run(agent, "stopped", 8 * DAY)
    run(agent, "stopped", DAY, started=9 * DAY)
    run(agent, "running", 9 * DAY)
    run(agent, "waiting", 8 * DAY)
    run(agent, "waiting", timedelta(minutes=10))
    response = page.get("/dashboard/")
    context = response.context
    assert context["running"] == 1 and context["incidents"] == 2
    assert len(context["waiting_runs"]) == 2
    row, empty = context["agents"]
    assert row["starts"] == 3 and row["waiting"] == 2 and row["success_rate"] == 50
    assert row["last"] == NOW - timedelta(minutes=10)
    assert empty["agent"] == idle and empty["last"] is None
    assert empty["success_rate"] is None and empty["starts"] == 0
    assert b"50%" in response.content and b"No runs yet" in response.content


def test_month_uses_utc_event_time_and_preserves_precision(
    page: Client, agent: Agent, company: Company
) -> None:
    old = run(agent, "succeeded", 60 * DAY)
    start = datetime(2027, 1, 1, tzinfo=UTC)
    end = datetime(2027, 2, 1, tzinfo=UTC)
    call(old, "125", start - timedelta(microseconds=1))
    call(old, "0.004", start)
    call(old, "1.230001", NOW)
    call(old, None, NOW)
    call(old, "256", end)
    call(old, None, end)
    second = Agent.objects.create(company=company, name="Second")
    call(run(second, "failed"), "0.003", NOW)
    with timezone.override("America/Los_Angeles"):
        response = page.get("/dashboard/")
    context = response.context
    assert context["cost"].usd == Decimal("1.237001") and context["cost"].unpriced == 1
    first, last = context["agents"]
    assert first["cost"].usd == Decimal("1.234001") and first["cost"].unpriced == 1
    assert last["cost"].usd == Decimal("0.003") and last["cost"].unpriced == 0
    html = response.content.decode().split('aria-labelledby="latest-title"')[0]
    assert all(word in html for word in ("UTC", "$1.24", "$1.23", "&lt;$0.01", "Known subtotal"))
    assert html.count("Unpriced calls: 1") == 2
    assert "$12,345" not in html and "$6,789" not in html


def test_only_unpriced_calls_never_look_free(page: Client, agent: Agent) -> None:
    item = run(agent, "running")
    call(item, None)
    call(item, None)
    response = page.get("/dashboard/")
    assert response.context["cost"].usd is None
    assert response.content.count(b"Unpriced calls: 2") == 3
    assert b"$0" not in response.content
    assert response.context["agents"][0]["success_rate"] is None


def test_free_price_is_distinct_from_unpriced(page: Client, agent: Agent) -> None:
    call(run(agent, "succeeded"), "0")
    html = page.get("/dashboard/").content
    assert html.count(b"$0.00") == 3 and b"Unpriced calls" not in html


def test_latest_costs_are_per_run_across_months(page: Client, agent: Agent) -> None:
    priced = run(agent, "succeeded", started=30 * DAY, goal="priced_run")
    call(priced, "1.234", NOW - 20 * DAY)
    call(priced, "0.004")
    mixed = run(agent, "running", goal="mixed_run")
    call(mixed, "0.002")
    call(mixed, None)
    call(run(agent, "failed", goal="unknown_run"), None)
    run(agent, "running", goal="empty_run")

    html = (
        page.get("/dashboard/").content.decode().split('<table aria-labelledby="latest-title">')[1]
    )
    assert "<th>Cost</th>" in html
    empty, unknown, partial, known = html.split("<tbody>")[1].split("</tr>")[:4]
    assert "empty_run" in empty and "No calls" in empty
    assert "unknown_run" in unknown and "Unpriced" in unknown and "$" not in unknown
    assert "mixed_run" in partial and "Known subtotal" in partial and "&lt;$0.01" in partial
    assert "priced_run" in known and "$1.24" in known and "Unpriced" not in known
    assert "$6,789" not in html and "$12,345" not in html


def test_latest_includes_older_calls_without_event_rows(page: Client, agent: Agent) -> None:
    item = run(agent, "succeeded")
    Run.objects.filter(pk=item.pk).update(calls=2, usd="2.3456", unpriced_count=1, priced=False)
    html = page.get("/dashboard/").content.decode()
    assert "$2.35" in html and "Known subtotal" in html and "Unpriced calls: 1" in html
    Run.objects.filter(pk=item.pk).update(usd=0, unpriced_count=2)
    html = page.get("/dashboard/").content.decode()
    assert "Unpriced calls: 2" in html and "$0" not in html


def test_ten_most_recent_updates_and_stale_threshold(page: Client, agent: Agent) -> None:
    run(agent, "running", DAY, goal="excluded")
    for age in range(7):
        run(agent, "succeeded", timedelta(hours=age + 1))
    stale = run(agent, "running", timedelta(minutes=30))
    fresh = run(agent, "running", timedelta(minutes=29, seconds=59), started=2 * DAY)
    newest = run(agent, "failed", started=20 * DAY)
    response = page.get("/dashboard/")
    items = [item for item, _ in response.context["latest"]]
    assert len(items) == 10 and items[:3] == [newest, fresh, stale]
    assert b"excluded" not in response.content
    assert response.content.count(b"No recent update") == 1


def test_empty_dashboard_and_language(page: Client) -> None:
    response = page.get("/dashboard/")
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    assert page.post("/dashboard/").status_code == 405
    assert all(
        label in response.content
        for label in (b"No agents yet", b"No runs need", b"Runs will appear", b"No calls")
    )
    page.cookies[settings.LANGUAGE_COOKIE_NAME] = "zh-hans"
    html = page.get("/dashboard/").content.decode()
    assert all(
        label in html for label in ("概览", "待人工处理", "本月费用", "设置", "还没有智能体")
    )


def test_refresh_is_local_to_dashboard_and_layout_is_shared(page: Client, agent: Agent) -> None:
    item = run(agent, "waiting")
    home = page.get("/dashboard/").content.decode()
    assert 'href="/dashboard/" aria-current="page"' in home
    assert "setInterval(refresh, 15000)" in home and "Pause updates" in home
    review = page.get(f"/runs/{item.pk}/").content.decode()
    assert 'name="note"' in review and 'href="/runs/" aria-current="page"' in review
    for html in (
        review,
        page.get("/login/").content.decode(),
        page.get("/missing/").content.decode(),
    ):
        assert "<style>" in html and 'href="#main"' in html
        assert "setInterval" not in html and 'http-equiv="refresh"' not in html


@pytest.mark.parametrize(
    "template", ["400.html", "403.html", "403_csrf.html", "404.html", "500.html"]
)
def test_error_layout_needs_no_session_or_database(template: str) -> None:
    html = render_to_string(template)
    assert "<style>" in html and 'class="guest"' in html and 'id="main"' in html
    assert "setInterval" not in html


@pytest.mark.parametrize("size", [1, 16])
def test_fixed_query_count(
    page: Client, company: Company, django_assert_num_queries: DjangoAssertNumQueries, size: int
) -> None:
    for index in range(size):
        agent = Agent.objects.create(company=company, name=f"Agent {index}")
        call(run(agent, "waiting"), "1")
    # Session, user, company, grouped runs, grouped costs, agents, queue and latest.
    with django_assert_num_queries(8):
        response = page.get("/dashboard/")
    assert len(response.context["agents"]) == size
    assert len(response.context["waiting_runs"]) == size
