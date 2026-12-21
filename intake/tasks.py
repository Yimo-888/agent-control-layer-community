"""Celery tasks for Shopify orders. The rules are in `intake.services`."""

from typing import Any

from billiard.einfo import ExceptionInfo
from celery import Task, shared_task

from intake.services import email_version_alert, finish_run, forget_alert, start_run


@shared_task
def handle_order(domain: str, order_id: int, amount: str, currency: str) -> None:
    """Handle one order from a shop: start its run, then decide it."""
    run = start_run(domain, order_id, amount, currency)
    if run is None:
        return
    # The rules engine determines whether the order needs review.
    finish_run(run, amount, currency)


class AlertTask(Task[[str], None]):
    """A task that lets its alert be raised again when it has failed for good."""

    def on_failure(
        self,
        exc: Exception,
        task_id: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        einfo: ExceptionInfo,
    ) -> None:
        """Remove the version's daily mark. Celery calls this after the last failed retry."""
        forget_alert(*args, **kwargs)


@shared_task(
    base=AlertTask, autoretry_for=(OSError,), retry_backoff=60, retry_jitter=False, max_retries=3
)
def send_version_alert(version: str) -> None:
    """Email the API version alert. A failed send is retried after 1, 2 and 4 minutes."""
    email_version_alert(version)
