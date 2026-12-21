"""Verify explicit language choices without changing the connector or stored events."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from django.conf import settings
from django.test import Client
from django.utils.translation import override

from accounts.models import User
from agents.models import Agent
from config.language import console_translation
from runtime.models import Run
from runtime.schema import Progress, Start
from runtime.services import configure, exchange, history


def test_language_cookie_and_login_return_path(db: None) -> None:
    client = Client(enforce_csrf_checks=True, HTTP_ACCEPT_LANGUAGE="zh-CN")
    page = client.get("/login/?next=/runs/")
    assert page.headers["Content-Language"] == "en"
    assert 'lang="en"' in page.content.decode() and "简体中文" in page.content.decode()
    form = {"language": "zh-hans", "next": "/login/?next=/runs/"}
    assert client.post("/language/", form).status_code == 403
    form["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
    response = client.post("/language/", form, follow=True)
    assert response.redirect_chain == [("/login/?next=/runs/", 302)]
    assert response.headers["Content-Language"] == "zh-hans"
    assert "Cookie" in response.headers["Vary"]
    page_zh = response.content.decode()
    assert all(word in page_zh for word in ['lang="zh-hans"', "登录", "密码", "English"])
    assert "登录" in client.get("/admin/login/").content.decode()
    assert "Log in" in Client().get("/login/").content.decode()
    assert client.post("/language/", form | {"language": "en"}).status_code == 302
    assert "Log in" in client.get("/login/").content.decode()


def test_invalid_language_and_external_redirect(client: Client, db: None) -> None:
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = "fr"
    assert client.get("/login/").headers["Content-Language"] == "en"
    response = client.post("/language/", {"language": "en", "next": "https://example.org/"})
    assert response.headers["Location"] == "/"


def test_chinese_pages_and_validation(client: Client, admin: User, agent: Agent) -> None:
    client.force_login(admin)
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = "zh-hans"
    pages = {
        "/agents/": "添加智能体",
        "/agents/add/": "描述",
        "/teams/": "添加团队",
        "/members/": "管理员",
        "/approvals/": "暂无待审批订单",
        "/audit/": "审计日志",
        "/runs/": "按追踪 ID 查找",
        f"/agents/{agent.pk}/connection/": "工具权限与预算",
        f"/agents/{agent.pk}/limits/": "订单限额（美元）",
    }
    for path, expected in pages.items():
        response = client.get(path)
        assert response.status_code == 200 and expected in response.content.decode(), path
    response = client.post("/agents/add/", {"name": agent.name})
    assert "公司内已有相同名称" in response.content.decode()


def test_review_keeps_wire_values_and_user_content(
    client: Client, admin: User, agent: Agent
) -> None:
    token = configure(agent, admin, "rotate")
    trace = uuid4()
    exchange(token, trace, Start(goal="lookup", version="v1", environment="test"))
    exchange(token, trace, Progress(kind="blocked", code="http_403", key="issue", tool="catalog"))
    run = Run.objects.get(trace=trace)
    url = f"/runs/{run.pk}/"
    client.force_login(admin)
    assert "Use another source" in client.get(url).content.decode()
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = "zh-hans"
    page = client.get(url).content.decode()
    assert all(
        s in page for s in ["改用其他数据源", "http_403", "catalog", 'class="waiting"', "时间线"]
    )
    note = "稍后再试 <script>unsafe</script>"
    form = {"step": "issue", "choice": "alternate", "note": note}
    assert client.post(url, form).status_code == 302
    assert "待处理步骤或权限已变更" in client.post(url, form).content.decode()
    page = client.get(url).content.decode()
    assert "人工反馈" in page and "稍后再试 &lt;script&gt;" in page
    result = client.get(f"/api/v1/runs/{trace}/", HTTP_AUTHORIZATION=f"Bearer {token}").json()
    assert result["status"] == "running"
    assert result["feedback"]["issue"] == {"choice": "alternate", "note": note}
    assert history(run).latest("pk").action == "human response"


def test_console_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CONTROL_LANGUAGE", raising=False)
    assert console_translation()("Username") == "Username"
    monkeypatch.setenv("CONTROL_LANGUAGE", "zh-hans")
    assert console_translation()("Username") == "用户名"


def test_compiled_chinese_catalog_is_current() -> None:
    source = Path(settings.LOCALE_PATHS[0]) / "zh_Hans/LC_MESSAGES/django.po"
    with override("zh-hans"):
        from django.utils.translation import gettext

        for entry in source.read_text().split("\n\n")[1:]:
            lines = entry.strip().splitlines()
            key = json.loads(lines[-2].removeprefix("msgid "))
            assert gettext(key) == json.loads(lines[-1].removeprefix("msgstr ")), key


def test_staff_uses_the_same_selector(admin_client: Client) -> None:
    admin_client.cookies[settings.LANGUAGE_COOKIE_NAME] = "zh-hans"
    home = admin_client.get("/admin/").content.decode()
    assert all(label in home for label in ["English", "账号管理", "公司", "订单接入"])


def test_translated_error_page(client: Client, admin: User, other_agent: Agent) -> None:
    client.force_login(admin)
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = "zh-hans"
    response = client.get(f"/agents/{other_agent.pk}/connection/")
    assert response.status_code == 404 and "页面不存在" in response.content.decode()
