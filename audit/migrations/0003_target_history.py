"""Look up steps within a single run without scanning other companies' logs."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("audit", "0002_append_only_trigger")]

    operations = [
        migrations.AddIndex(
            model_name="auditentry",
            index=models.Index(
                fields=["company", "target_type", "target_id", "id"], name="audit_target_history"
            ),
        )
    ]
