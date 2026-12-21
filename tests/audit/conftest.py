"""Shared fixture: one audit entry in the first company."""

import pytest

from accounts.models import Team, User
from audit.models import AuditEntry
from audit.services import record


@pytest.fixture
def entry(admin: User, team: Team) -> AuditEntry:
    return record(company=team.company, actor=admin, action="created", target=team)
