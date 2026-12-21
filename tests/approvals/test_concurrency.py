"""Two decisions at the same moment, each on its own database connection."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import connection

from accounts.models import Role, User
from agents.models import Agent
from approvals.models import Approval, Status
from approvals.services import AlreadyDecidedError, resolve
from audit.models import AuditEntry
from tests.approvals.conftest import make_approval
from tests.conftest import make_user


@pytest.mark.django_db(transaction=True)
def test_two_decisions_at_once_record_only_one(agent: Agent) -> None:
    approval_id = make_approval(agent).pk
    admins = [make_user(agent.company, Role.ADMIN), make_user(agent.company, Role.ADMIN)]
    both_ready = Barrier(2, timeout=10)

    def decide(user_id: int, status: Status) -> bool:
        try:
            user = User.objects.get(pk=user_id)
            pending = Approval.objects.get(pk=approval_id)
            both_ready.wait()
            resolve(pending, status, user)
        except AlreadyDecidedError:
            return False
        finally:
            connection.close()
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = [admin.pk for admin in admins]
        decided = list(pool.map(decide, ids, [Status.APPROVED, Status.REJECTED]))

    assert sorted(decided) == [False, True]
    winner = Status.APPROVED if decided[0] else Status.REJECTED
    assert Approval.objects.get().status == winner
    assert [entry.action for entry in AuditEntry.objects.all()] == [winner]
