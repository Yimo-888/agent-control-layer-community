"""Versioned price lookup and audited company overrides."""

from datetime import datetime

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from accounts.models import Company, User
from accounts.services import company_for
from audit.services import record
from runtime.models import PRICE_RATES, ModelAlias, ModelPrice, Run

LEGACY = "@legacy"


def active_prices(at: datetime) -> QuerySet[ModelPrice]:
    """Start is inclusive and end is exclusive, including for scheduled prices."""
    return ModelPrice.objects.filter(
        Q(effective_to__isnull=True) | Q(effective_to__gt=at), effective_from__lte=at
    )


def price_for(run: Run, provider: str, model: str, at: datetime) -> ModelPrice | None:
    """Prefer exact names across both scopes, then try one dated alias."""
    prices = active_prices(at)
    if not provider:
        return prices.filter(
            model=model,
            company_id=run.company_id,
            source=ModelPrice.Source.LEGACY,
            provider__in=[LEGACY, f"{LEGACY}/{run.agent_id}"],
        ).first()
    candidates = (
        prices.filter(Q(company_id=run.company_id) | Q(company__isnull=True), provider=provider)
        .exclude(source=ModelPrice.Source.LEGACY)
        .order_by("company_id")  # PostgreSQL sorts NULL last.
    )
    exact = candidates.filter(model=model).first()
    if exact:
        return exact
    target = ModelAlias.objects.filter(
        Q(effective_to__isnull=True) | Q(effective_to__gt=at),
        provider=provider,
        alias=model,
        effective_from__lte=at,
    ).values("target")[:1]
    return candidates.filter(model=target).first()


def conflicts(company: Company) -> QuerySet[ModelPrice]:
    """List unresolved agent-specific exceptions in the signed-in company."""
    return active_prices(timezone.now()).filter(
        company=company, source=ModelPrice.Source.LEGACY, provider__startswith=LEGACY + "/"
    )


def _require_admin(company: Company, actor: User) -> None:
    if not actor.is_active or company_for(actor, admin_only=True) != company:
        raise PermissionDenied


def _record(company: Company, price: ModelPrice, actor: User, action: str) -> None:
    fields = (
        *PRICE_RATES,
        "context_threshold",
        "effective_from",
        "effective_to",
    )
    record(
        company=company,
        actor=actor,
        action=action,
        target=price,
        changes={name: {"from": None, "to": getattr(price, name)} for name in fields},
    )


@transaction.atomic
def add_price(company: Company, actor: User, price: ModelPrice) -> None:
    """Close the previous company version and insert the new one atomically."""
    _require_admin(company, actor)
    if price.provider.startswith("@") or price.pk:
        raise ValidationError("Reserved provider or existing price")
    price.company = company
    price.source = ModelPrice.Source.ADMIN
    previous = (
        active_prices(price.effective_from)
        .select_for_update()
        .filter(company=company, provider=price.provider, model=price.model)
        .first()
    )
    if previous:
        if previous.effective_from == price.effective_from:
            raise ValidationError("Duplicate effective date")
        previous.effective_to = price.effective_from
        previous.save(update_fields=["effective_to"])
    price.full_clean(validate_constraints=False)
    price.save(force_insert=True)
    _record(company, price, actor, "price added")


@transaction.atomic
def confirm_free(company: Company, actor: User, price_id: int) -> None:
    """Confirm free usage for this company and this imported version only."""
    _require_admin(company, actor)
    price = (
        active_prices(timezone.now())
        .select_for_update()
        .get(pk=price_id, company__isnull=True, source=ModelPrice.Source.IMPORT)
    )
    if not price.needs_free_confirmation:
        raise ModelPrice.DoesNotExist
    if price.confirmed_free_for.filter(pk=company.pk).exists():
        return
    price.confirmed_free_for.add(company)
    record(
        company=company,
        actor=actor,
        action="free price confirmed",
        target=price,
        changes={"confirmed_free": {"from": False, "to": True}},
    )


@transaction.atomic
def resolve_conflict(company: Company, actor: User, price_id: int) -> None:
    """Adopt one existing migrated rate for future provider-less usage in this company."""
    _require_admin(company, actor)
    options = conflicts(company)
    chosen = options.get(pk=price_id)
    rows = list(options.filter(model=chosen.model).order_by("pk").select_for_update())
    if not rows:
        raise ModelPrice.DoesNotExist
    now = timezone.now()
    ModelPrice.objects.filter(pk__in=[row.pk for row in rows]).update(effective_to=now)
    price = ModelPrice.objects.create(
        company=company,
        provider=LEGACY,
        model=chosen.model,
        source=ModelPrice.Source.LEGACY,
        input_price=chosen.input_price,
        output_price=chosen.output_price,
        effective_from=now,
    )
    _record(company, price, actor, "legacy price resolved")
