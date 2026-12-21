"""Shared fixtures: two companies, each with a team, an admin and an active agent."""

import pytest
from django.contrib.auth.signals import user_logged_in
from django.test import Client

from accounts.models import Company, Role, Team, User
from accounts.services import record_session
from agents.models import Agent, Status


class QuietClient(Client):
    """The test client, but its `force_login` shortcut writes no "logged in" audit entry.

    Tests of other pages count audit entries. A login through the real page is still recorded.
    """

    def force_login(self, user: User, backend: str | None = None) -> None:
        """Log the user in without the audit entry."""
        was_recording = user_logged_in.disconnect(record_session)
        try:
            super().force_login(user, backend)
        finally:
            if was_recording:
                user_logged_in.connect(record_session)


@pytest.fixture
def client() -> Client:
    return QuietClient()


def make_user(company: Company | None, role: Role = Role.VIEWER) -> User:
    """Create a user whose username says who they are, for example `admin-1-at-example-co`."""
    place = company.name.lower().replace(" ", "-") if company else "no-company"
    name = f"{role}-{User.objects.count() + 1}-at-{place}"
    return User.objects.create_user(name, company=company, role=role)


@pytest.fixture
def company(db: None) -> Company:
    return Company.objects.create(name="Example Co")


@pytest.fixture
def other_company(db: None) -> Company:
    return Company.objects.create(name="Other Co")


@pytest.fixture
def team(company: Company) -> Team:
    return Team.objects.create(company=company, name="Support")


@pytest.fixture
def other_team(other_company: Company) -> Team:
    return Team.objects.create(company=other_company, name="Other team")


@pytest.fixture
def admin(company: Company) -> User:
    return make_user(company, Role.ADMIN)


@pytest.fixture
def approver(company: Company) -> User:
    return make_user(company, Role.APPROVER)


@pytest.fixture
def other_admin(other_company: Company) -> User:
    return make_user(other_company, Role.ADMIN)


@pytest.fixture
def agent(company: Company) -> Agent:
    return Agent.objects.create(company=company, name="Order checker", status=Status.ACTIVE)


@pytest.fixture
def other_agent(other_company: Company) -> Agent:
    return Agent.objects.create(company=other_company, name="Other agent", status=Status.ACTIVE)
