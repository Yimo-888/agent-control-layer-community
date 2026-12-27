"""Copy existing policy rates without changing the policies or rewriting old audit records."""

from collections import defaultdict
from decimal import Decimal

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.models import Count
from django.utils import timezone


def migrate_prices(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    db = schema_editor.connection.alias
    connections = apps.get_model("runtime", "Connection").objects.using(db)
    prices = apps.get_model("runtime", "ModelPrice").objects.using(db)
    runs = apps.get_model("runtime", "Run").objects.using(db)
    audit = apps.get_model("audit", "AuditEntry").objects.using(db)
    grouped: dict[tuple[int, str], dict[int, tuple[Decimal, ...]]] = defaultdict(dict)
    for company, agent, policy in connections.values_list(
        "agent__company_id", "agent_id", "policy"
    ):
        for model, rates in policy.get("prices", {}).items():
            grouped[company, model][agent] = tuple(map(Decimal, rates))

    start = timezone.now()
    # A reverse leaves the full version history in place, including resolved conflicts.
    migrated = set(prices.filter(source="legacy").values_list("company_id", "model"))
    for (company, model), by_agent in grouped.items():
        if (company, model) in migrated:
            continue
        # '@' is reserved. Conflicting rows stay addressable only by their original agent.
        conflict = len(set(by_agent.values())) > 1
        for agent, (inputs, outputs) in by_agent.items():
            prices.create(
                company_id=company,
                provider=f"@legacy/{agent}" if conflict else "@legacy",
                model=model,
                source="legacy",
                input_price=inputs,
                output_price=outputs,
                effective_from=start,
            )
            if not conflict:
                break

    # The original service omitted 'usd' for unknown prices and kept the known subtotal.
    missing = (
        audit.filter(target_type="runtime.run", action="usage")
        .exclude(changes__has_key="usd")
        .values("company_id", "target_id")
        .annotate(total=Count("pk"))
    )
    for row in missing:
        runs.filter(company_id=row["company_id"], pk=row["target_id"], unpriced_count=0).update(
            unpriced_count=row["total"]
        )


class Migration(migrations.Migration):
    dependencies = [
        ("runtime", "0002_model_prices_and_usage_events"),
        ("audit", "0003_target_history"),
    ]
    operations = [migrations.RunPython(migrate_prices, migrations.RunPython.noop)]
