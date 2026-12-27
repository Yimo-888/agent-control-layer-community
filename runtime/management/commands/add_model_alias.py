"""Version a shared, provider-scoped alias. Only operators can change the shared catalog."""

import re
from argparse import ArgumentParser
from datetime import datetime
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from runtime.models import ModelAlias
from runtime.schema import LABEL_PATTERN, MODEL_PATTERN


class Command(BaseCommand):
    """Switch an alias atomically at a timezone-aware instant."""

    help = "Set a dated shared alias for an exact model ID in the same provider"

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Accept ISO 8601 dates with an explicit UTC offset."""
        parser.add_argument("provider")
        parser.add_argument("alias")
        parser.add_argument("target")
        parser.add_argument("--start", type=datetime.fromisoformat)
        parser.add_argument("--end", type=datetime.fromisoformat)

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        """Close the active version. Validation failure rolls back both writes."""
        provider, alias, target = (options[key] for key in ("provider", "alias", "target"))
        start, end = options["start"] or timezone.now(), options["end"]
        if not re.fullmatch(LABEL_PATTERN, provider) or not all(
            re.fullmatch(MODEL_PATTERN, name) for name in (alias, target)
        ):
            raise CommandError("Invalid provider or model identifier")
        if timezone.is_naive(start) or (end and (timezone.is_naive(end) or end <= start)):
            raise CommandError("Supply timezone-aware dates with end after start")
        previous = (
            ModelAlias.objects.select_for_update()
            .filter(
                Q(effective_to__isnull=True) | Q(effective_to__gt=start),
                provider=provider,
                alias=alias,
                effective_from__lte=start,
            )
            .first()
        )
        if previous:
            if previous.target == target and previous.effective_to == end:
                return
            if previous.effective_from == start:
                raise CommandError("Duplicate alias start")
            previous.effective_to = start
            previous.save(update_fields=["effective_to"])
        try:
            ModelAlias.objects.create(
                provider=provider,
                alias=alias,
                target=target,
                effective_from=start,
                effective_to=end,
            )
        except IntegrityError as exc:
            raise CommandError(
                "Alias requires a direct shared price for the entire interval. "
                "Check for missing targets, loops, chains or overlapping dates."
            ) from exc
