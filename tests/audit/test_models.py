"""Proof that audit entries cannot be changed or deleted, in Django or in the database."""

from collections.abc import Callable

import pytest
from django.db import DatabaseError, connection, models, transaction
from django.db.models import ProtectedError

from accounts.models import User
from audit.models import AppendOnlyError, AuditEntry

type Change = Callable[[models.QuerySet[AuditEntry]], object]


def test_model_refuses_to_change_an_entry(entry: AuditEntry) -> None:
    entry.action = "forged"
    with pytest.raises(AppendOnlyError):
        entry.save()
    assert AuditEntry.objects.get().action == "created"


def test_model_refuses_to_delete_an_entry(entry: AuditEntry) -> None:
    with pytest.raises(AppendOnlyError):
        entry.delete()
    assert AuditEntry.objects.count() == 1


@pytest.mark.parametrize(
    "change",
    [
        lambda entries: entries.update(action="forged"),
        lambda entries: entries.bulk_update(list(entries), ["action"]),
        lambda entries: entries.delete(),
    ],
    ids=["update", "bulk_update", "delete"],
)
def test_queryset_refuses_bulk_changes(entry: AuditEntry, change: Change) -> None:
    with pytest.raises(AppendOnlyError), transaction.atomic():
        change(AuditEntry.objects.all())
    assert AuditEntry.objects.get().action == "created"


@pytest.mark.parametrize(
    "sql", ["UPDATE audit_auditentry SET action = 'forged'", "DELETE FROM audit_auditentry"]
)
def test_database_refuses_raw_sql_changes(entry: AuditEntry, sql: str) -> None:
    with (
        pytest.raises(DatabaseError, match="append-only"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql)
    assert AuditEntry.objects.get().action == "created"


@pytest.mark.parametrize(
    "change",
    [lambda entries: entries.update(action="forged"), lambda entries: entries.delete()],
    ids=["update", "delete"],
)
def test_database_refuses_changes_that_skip_the_model_checks(
    entry: AuditEntry, change: Change
) -> None:
    plain_queryset: models.QuerySet[AuditEntry] = models.QuerySet(AuditEntry)
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        change(plain_queryset)
    assert AuditEntry.objects.get().action == "created"


def test_company_and_actor_of_an_entry_cannot_be_deleted(entry: AuditEntry, admin: User) -> None:
    with pytest.raises(ProtectedError):
        admin.delete()
    with pytest.raises(ProtectedError):
        entry.company.delete()
