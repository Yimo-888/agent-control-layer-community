"""Access rules for company data."""

from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.signals import user_logged_in
from django.dispatch import Signal

from accounts.models import Company, Role, User
from audit.services import record


def company_for(user: User | AnonymousUser, *, admin_only: bool) -> Company | None:
    """Return the company whose data the user may open, or None to reject.

    Reading needs a logged-in user who belongs to a company.
    Admin-only actions also need the admin role.
    """
    if not isinstance(user, User) or (admin_only and user.role != Role.ADMIN):
        return None
    return user.company


def record_session(signal: Signal, user: User | None, **kwargs: Any) -> None:
    """Write a login or a logout to the audit log of the user's company.

    Django sends the two signals this listens to on every login and logout, also in the
    Django admin. Platform staff have no company, so there is no log to write theirs to.
    """
    if user and user.company:
        action = "logged in" if signal is user_logged_in else "logged out"
        record(company=user.company, actor=user, action=action, target=user)


def record_failed_login(username: str | None) -> None:
    """Write a failed login to the audit log of the company whose user has this username.

    Nobody is logged in, so the entry has no actor. A name that belongs to no company user
    has no log to go to. The password is never passed in.
    """
    user = User.objects.filter(username=username).select_related("company").first()
    if user and user.company:
        record(company=user.company, actor=None, action="login failed", target=user)
