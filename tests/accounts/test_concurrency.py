"""Two changes at the same moment, each on its own database connection."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.core.exceptions import ValidationError
from django.db import connection

from accounts.models import Company, Role, User
from tests.conftest import make_user


@pytest.mark.django_db(transaction=True)
def test_two_demotions_at_once_cannot_leave_zero_admins(company: Company) -> None:
    admins = [make_user(company, Role.ADMIN), make_user(company, Role.ADMIN)]
    both_ready = Barrier(2, timeout=10)

    def demote(user_id: int) -> bool:
        try:
            user = User.objects.get(pk=user_id)
            user.role = Role.VIEWER
            both_ready.wait()
            user.save()
        except ValidationError:
            return False
        finally:
            connection.close()
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        demoted = list(pool.map(demote, [admin.pk for admin in admins]))

    assert sorted(demoted) == [False, True]
    assert User.objects.filter(company=company, role=Role.ADMIN, is_active=True).count() == 1
