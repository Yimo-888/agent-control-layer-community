"""Login rate limits on top of django-axes, and the client address they count by.

django-axes applies the first rule from the AXES_* settings: five failed logins for one
username from one address lock that pair for 15 minutes. This module adds the second rule
(too many failed logins for one username, from any address) and the audit record.
"""

from datetime import datetime
from ipaddress import ip_address
from typing import Any

from axes.handlers.database import AxesDatabaseHandler
from axes.helpers import get_client_username
from axes.models import AccessFailureLog
from django.conf import settings
from django.http import HttpRequest

from accounts.models import User
from accounts.services import record_failed_login


def client_address(request: HttpRequest) -> str | None:
    """Return the address of the client that sent the request.

    With `TRUSTED_PROXIES = 0` it is the address of the connection. With n proxies in front
    of the app, each must append the address it got the request from to X-Forwarded-For, and
    the client is entry n from the right. Entries further left can be forged by the client.
    A request without a valid entry there did not pass the proxies, so its connection counts.
    """
    hops = request.headers.get("X-Forwarded-For", "").split(",")
    proxies = settings.TRUSTED_PROXIES
    if 0 < proxies <= len(hops):
        try:
            return str(ip_address(hops[-proxies].strip()))
        except ValueError:
            pass
    return request.META.get("REMOTE_ADDR")


def _window_start(request: HttpRequest) -> datetime:
    """Return the time before which a failed login no longer counts for the second rule."""
    attempt_time: datetime = request.axes_attempt_time  # type: ignore[attr-defined]
    return attempt_time - settings.LOGIN_USERNAME_WINDOW


class LoginLimitHandler(AxesDatabaseHandler):
    """The django-axes handler, plus the username-wide rule and the audit record."""

    def is_locked(self, request: HttpRequest, credentials: dict[str, Any] | None = None) -> bool:
        """Say whether either rule locks this login attempt."""
        if super().is_locked(request, credentials):
            return True
        failures = AccessFailureLog.objects.filter(
            username=get_client_username(request, credentials),
            attempt_time__gt=_window_start(request),
        )
        return failures.count() >= settings.LOGIN_USERNAME_FAILURE_LIMIT

    def user_login_failed(
        self,
        sender: object,
        credentials: dict[str, Any],
        request: HttpRequest | None = None,
        **kwargs: Any,
    ) -> None:
        """Count a failed login and write it to the audit log.

        An attempt that a lock refused is not counted and not recorded, so a locked-out
        client can neither extend the lock nor fill the audit log.
        """
        refused = request is None or request.axes_locked_out  # type: ignore[attr-defined]
        super().user_login_failed(sender, credentials, request, **kwargs)
        if request is not None and not refused:
            record_failed_login(get_client_username(request, credentials))
            AccessFailureLog.objects.filter(attempt_time__lte=_window_start(request)).delete()

    def user_logged_in(
        self, sender: object, request: HttpRequest, user: User, **kwargs: Any
    ) -> None:
        """Reset both counts of the user who logged in."""
        super().user_logged_in(sender, request, user, **kwargs)  # type: ignore[no-untyped-call]
        AccessFailureLog.objects.filter(username=user.get_username()).delete()
