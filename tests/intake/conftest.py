"""Shared fixtures: one shop in each company, and helpers that build signed deliveries."""

import base64
import hmac
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from django.conf import settings
from django.test import Client

from agents.models import Agent
from config import celery_app
from intake.models import Shop

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

ORDER = (Path(__file__).parent / "payloads" / "order_create.json").read_bytes()
ORDER_ID = 123456789012345678
DOMAIN = "example-co.myshopify.com"
OTHER_DOMAIN = "other-co.myshopify.com"


def order(**changes: Any) -> bytes:
    """Return the order payload from the repo with some fields changed."""
    return json.dumps(json.loads(ORDER) | changes).encode()


def sign(body: bytes, secret: str | None = None) -> str:
    """Sign a body the way Shopify does, with the app secret unless another is given."""
    key = (settings.SHOPIFY_APP_SECRET if secret is None else secret).encode()
    return base64.b64encode(hmac.digest(key, body, "sha256")).decode()


def deliver(
    client: Client,
    body: bytes = ORDER,
    domain: str = DOMAIN,
    signature: str | None = None,
    version: str | None = None,
) -> "_MonkeyPatchedWSGIResponse":
    """Post a body to the webhook endpoint with Shopify's headers.

    The API version is the pinned one unless another is given.
    """
    headers = {
        "X-Shopify-Hmac-Sha256": sign(body) if signature is None else signature,
        "X-Shopify-Shop-Domain": domain,
        "X-Shopify-Topic": "orders/create",
        "X-Shopify-API-Version": settings.SHOPIFY_API_VERSION if version is None else version,
    }
    return client.post(
        "/shopify/webhooks/orders/", body, content_type="application/json", headers=headers
    )


@pytest.fixture
def shop(agent: Agent) -> Shop:
    return Shop.objects.create(company=agent.company, agent=agent, domain=DOMAIN)


@pytest.fixture
def other_shop(other_agent: Agent) -> Shop:
    return Shop.objects.create(company=other_agent.company, agent=other_agent, domain=OTHER_DOMAIN)


@pytest.fixture
def eager_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run each queued task at once. As with a real worker, a failed task fails no request."""
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)
