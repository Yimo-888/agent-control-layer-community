"""Rules for Shopify order webhooks: check the signature, read the order, run it once."""

import base64
import hmac
import json
import logging
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction

from agents.services import AgentNotRunnableError, runnable_agent
from approvals.models import AGENT_PAUSED
from approvals.services import check_order, hold_order
from audit.services import save_change
from intake.models import Run, Shop, Status

logger = logging.getLogger(__name__)
ONE_DAY = 24 * 60 * 60  # seconds
ALERT_COUNT = "shopify-version-alert-count"  # cache key: the alerts raised in the last day


def valid_signature(body: bytes, signature: str) -> bool:
    """Say whether Shopify signed exactly this body with the app secret."""
    secret = settings.SHOPIFY_APP_SECRET.encode()
    expected = base64.b64encode(hmac.digest(secret, body, "sha256"))
    return bool(secret) and hmac.compare_digest(expected, signature.encode())


def _mark(version: str) -> str:
    return f"shopify-version-alert:{version}"


def alert_due(version: str) -> bool:
    """Say whether a delivery's API version should raise an alert. Every mismatch is logged.

    An alert is due when the version differs from the pinned one, at most once a day for each
    version received: the first delivery leaves a mark in the cache that expires after a day.
    All versions together raise at most SHOPIFY_VERSION_ALERT_DAILY_CAP alerts a day; after
    that a new version is only logged. While no version is pinned, no alert is due.
    """
    pinned = settings.SHOPIFY_API_VERSION
    if version == pinned:
        return False
    logger.warning("Shopify sent API version %r; the pinned version differs.", version)
    if not pinned or not cache.add(_mark(version), True, timeout=ONE_DAY):
        return False
    cache.add(ALERT_COUNT, 0, timeout=ONE_DAY)
    cap = settings.SHOPIFY_VERSION_ALERT_DAILY_CAP
    if cache.incr(ALERT_COUNT) > cap:
        logger.warning("No alert for API version %r: the daily cap of %d is reached.", version, cap)
        return False
    return True


def forget_alert(version: str) -> None:
    """Remove a version's mark, so its next delivery can raise the alert again that day."""
    cache.delete(_mark(version))


def email_version_alert(version: str) -> None:
    """Email the alert for a delivery with another API version, unless sending is off.

    The result is logged. An email that cannot be sent raises the mail backend's error.
    """
    if not settings.SHOPIFY_VERSION_ALERT_SENDING:
        logger.info("No alert sent for Shopify API version %r: sending is off.", version)
        return
    send_mail(
        "Shopify API version mismatch",
        f"A Shopify delivery used API version {version!r}. "
        f"The pinned version is {settings.SHOPIFY_API_VERSION!r}. The order is still handled.\n"
        "This alert is sent at most once a day for each version received.",
        None,
        settings.SHOPIFY_VERSION_ALERT_RECIPIENTS,
    )
    logger.info("Alert sent for Shopify API version %r.", version)


def read_order(body: bytes) -> dict[str, Any]:
    """Return the three fields a run needs from an order payload. Nothing else is kept.

    The payload is untrusted. An amount or currency that is not text of the expected form
    becomes empty, and the rules engine then sends the order to approval.
    Raises ValueError if the body is not an order with a numeric ID.
    """
    payload = json.loads(body)
    order_id = payload.get("id") if isinstance(payload, dict) else None
    if not isinstance(order_id, int) or not 0 < order_id < 2**63:
        raise ValueError("The payload is not an order.")
    amount, currency = payload.get("total_price"), payload.get("currency")
    return {
        "order_id": order_id,
        "amount": amount if isinstance(amount, str) else "",
        "currency": currency if isinstance(currency, str) and len(currency) == 3 else "",
    }


def start_run(domain: str, order_id: int, amount: str, currency: str) -> Run | None:
    """Start the run for a shop's order. Return None when there is nothing left to do.

    The key is company, shop and order ID, so a second delivery of an order makes no second
    run. A run that is still running is returned again, so a retried task can finish it.
    An order from an unknown shop is logged and dropped. If the shop's agent is paused, no
    step of the agent runs: the run is closed at once and the order goes to the inbox.
    """
    shop = Shop.objects.select_related("company").filter(domain=domain).first()
    if shop is None:
        logger.warning("Order %s was dropped: it came from the unknown shop %r.", order_id, domain)
        return None
    with transaction.atomic():
        try:
            runnable_agent(shop.company, shop.agent_id)
            may_run = True
        except AgentNotRunnableError:
            may_run = False
        run, _ = Run.objects.get_or_create(
            company=shop.company, shop=shop, order_id=order_id, defaults={"agent_id": shop.agent_id}
        )
        if not may_run:
            finish_run(run, amount, currency)
    return run if may_run and run.status == Status.RUNNING else None


def finish_run(run: Run, amount: str, currency: str) -> None:
    """Close a running run and record it, in one transaction.

    The rules engine decides the order: allowed, or held in the inbox with the engine's
    reason. If the agent is paused, nothing is decided: the run is stopped and the order goes
    to the inbox with the reason "agent paused". The run's row is locked, and a run that is
    no longer running is left alone, so an order is closed once and a stopped run is final.
    """
    with transaction.atomic():
        locked = Run.objects.select_for_update().get(pk=run.pk)
        if locked.status != Status.RUNNING:
            return
        company, order_ref = locked.company, str(locked.order_id)
        try:
            agent = runnable_agent(company, locked.agent_id)
        except AgentNotRunnableError:
            hold_order(locked.agent, order_ref, amount, currency, AGENT_PAUSED)
            status = Status.STOPPED
        else:
            held = check_order(agent, order_ref, amount, currency)
            status = Status.HELD if held else Status.ALLOWED
        save_change(locked, "status", status, company=company, actor=None, action=f"run {status}")
