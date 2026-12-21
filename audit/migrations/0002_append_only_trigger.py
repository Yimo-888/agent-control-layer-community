from django.db import migrations

BLOCK_CHANGES = """
CREATE FUNCTION audit_auditentry_refuse_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit entries are append-only: % refused', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER audit_auditentry_append_only
    BEFORE UPDATE OR DELETE ON audit_auditentry
    FOR EACH ROW EXECUTE FUNCTION audit_auditentry_refuse_change();
"""

ALLOW_CHANGES = """
DROP TRIGGER audit_auditentry_append_only ON audit_auditentry;
DROP FUNCTION audit_auditentry_refuse_change();
"""


class Migration(migrations.Migration):
    """Make the database refuse UPDATE and DELETE on audit entries."""

    dependencies = [("audit", "0001_initial")]

    operations = [migrations.RunSQL(BLOCK_CHANGES, reverse_sql=ALLOW_CHANGES)]
