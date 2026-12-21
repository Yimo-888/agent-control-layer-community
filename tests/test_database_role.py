"""Proof that the app's database role can use the tables but cannot drop or truncate them."""

import os
from collections.abc import Iterator

import psycopg
import pytest
from django.conf import settings
from django.db import connection

ADD_ENTRY = """
WITH company AS (INSERT INTO accounts_company (name) VALUES ('Role Co') RETURNING id)
INSERT INTO audit_auditentry
    (company_id, action, target_type, target_id, target_label, changes, created_at)
SELECT id, 'created', 'accounts.company', id, 'Role Co', '{}', now() FROM company
"""
TABLES_WITH_WRONG_RIGHTS = """
SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' AND NOT (
    relowner <> current_user::regrole
    AND NOT has_table_privilege(oid, 'TRUNCATE')
    AND has_table_privilege(oid, 'SELECT')
    AND has_table_privilege(oid, 'INSERT')
    AND has_table_privilege(oid, 'UPDATE')
    AND has_table_privilege(oid, 'DELETE')
)
"""


@pytest.fixture
def app_role(db: None) -> Iterator[psycopg.Cursor]:
    """Log in to the test database as the app role. Nothing the test does is kept."""
    database = connection.settings_dict
    with (
        psycopg.connect(
            dbname=database["NAME"],
            host=database["HOST"],
            port=database["PORT"],
            user=settings.POSTGRES_APP_USER,
            password=os.environ["POSTGRES_APP_PASSWORD"],
        ) as app_connection,
        app_connection.cursor() as cursor,
    ):
        yield cursor
        app_connection.rollback()


def test_app_role_can_add_and_read_an_audit_entry(app_role: psycopg.Cursor) -> None:
    app_role.execute(ADD_ENTRY)
    app_role.execute("SELECT action, target_label FROM audit_auditentry")
    assert app_role.fetchall() == [("created", "Role Co")]


@pytest.mark.parametrize(
    "statement",
    [
        "TRUNCATE audit_auditentry",
        "DROP TABLE audit_auditentry",
        "ALTER TABLE audit_auditentry DISABLE TRIGGER audit_auditentry_append_only",
        "DROP TRIGGER audit_auditentry_append_only ON audit_auditentry",
        "DROP FUNCTION audit_auditentry_refuse_change CASCADE",
        "ALTER TABLE audit_auditentry OWNER TO CURRENT_USER",
        "CREATE TABLE forged (id int)",
    ],
)
def test_app_role_cannot_remove_the_audit_table_or_its_protection(
    app_role: psycopg.Cursor, statement: str
) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_role.execute(statement)


@pytest.mark.parametrize(
    "statement", ["UPDATE audit_auditentry SET action = 'forged'", "DELETE FROM audit_auditentry"]
)
def test_app_role_cannot_change_or_delete_an_audit_entry(
    app_role: psycopg.Cursor, statement: str
) -> None:
    app_role.execute(ADD_ENTRY)
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        app_role.execute(statement)


def test_app_role_can_use_every_table_and_can_truncate_or_drop_none(
    app_role: psycopg.Cursor,
) -> None:
    app_role.execute(TABLES_WITH_WRONG_RIGHTS)
    assert app_role.fetchall() == []
