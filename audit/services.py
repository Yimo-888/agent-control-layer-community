"""Write to the audit log."""

from collections.abc import Mapping
from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.db import models, transaction
from django.forms import ModelForm, PasswordInput

from accounts.models import Company, User
from audit.models import AuditEntry


def record(
    *,
    company: Company,
    actor: User | AnonymousUser | None,
    action: str,
    target: models.Model,
    changes: Mapping[str, Any] | None = None,
) -> AuditEntry:
    """Add one entry to the company's audit log.

    `actor` is the user who acted: a user of the company, or platform staff working in the
    Django admin. None means the system acted.
    Call this in the same transaction as the change it describes.
    """
    if actor is not None and not (isinstance(actor, User) and _may_act_in(actor, company)):
        raise ValueError("The actor must be a user of the company or platform staff.")
    return AuditEntry.objects.create(
        company=company,
        actor=actor,
        action=action,
        target_type=target._meta.label_lower,
        target_id=target.pk,
        target_label=str(target)[:200],
        changes=changes or {},
    )


def _may_act_in(actor: User, company: Company) -> bool:
    """Say whether the user is one of the company's own, or platform staff (no company)."""
    return actor.company_id == company.pk or (actor.is_staff and actor.company_id is None)


def save_change(
    target: models.Model,
    field: str,
    value: object,
    *,
    company: Company,
    actor: User | AnonymousUser | None,
    action: str,
) -> None:
    """Set one field of a stored object and record it, in one transaction.

    The row is locked first. Nothing is saved or recorded if the field already has the value.
    """
    with transaction.atomic():
        locked = type(target)._default_manager.select_for_update().get(pk=target.pk)
        old = getattr(locked, field)
        if old == value:
            return
        setattr(locked, field, value)
        locked.save()
        changes = {field: {"from": old, "to": value}}
        record(company=company, actor=actor, action=action, target=locked, changes=changes)


def form_changes(form: ModelForm[Any]) -> dict[str, dict[str, Any]]:
    """Describe what a valid form changed, as {field: {"from": old, "to": new}}.

    Related objects are stored by ID. A password field is left out, so its value is never stored.
    """
    return {
        name: {"from": _plain(form.initial.get(name)), "to": _plain(form.cleaned_data[name])}
        for name in form.changed_data
        if not isinstance(form.fields[name].widget, PasswordInput)
    }


def _plain(value: object) -> object:
    if isinstance(value, models.Model):
        return value.pk
    if isinstance(value, list | models.QuerySet):
        return [_plain(item) for item in value]
    return value
