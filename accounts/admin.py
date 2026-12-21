"""Django admin for platform staff: create companies and their first users."""

from typing import Any

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.db import models, transaction
from django.forms import ModelForm
from django.http import HttpRequest, HttpResponse
from django.utils.translation import gettext_lazy as _

from accounts.models import Company, Team, User
from audit.services import form_changes, record


class NoDelete:
    """Admin mixin that removes every delete option. Deactivate a user instead."""

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:
        """Refuse delete for everyone, including superusers."""
        return False


class Audited(admin.ModelAdmin[Any]):
    """Admin mixin that writes every add and change to the audit log of the object's company."""

    def save_model(
        self, request: HttpRequest, obj: models.Model, form: ModelForm[Any], change: bool
    ) -> None:
        """Save the object and record who changed what. The admin page is one transaction."""
        super().save_model(request, obj, form, change)
        # every audited model except Company has a company
        company = obj if isinstance(obj, Company) else obj.company  # type: ignore[attr-defined]
        if company and form.changed_data:
            record(
                company=company,
                actor=request.user,
                action="updated" if change else "created",
                target=obj,
                changes=form_changes(form),
            )


@admin.register(Company)
class CompanyAdmin(NoDelete, Audited, admin.ModelAdmin[Company]):
    """Companies can be added and renamed, not deleted. Limits are set in the product."""

    readonly_fields = ("order_limit",)


@admin.register(Team)
class TeamAdmin(NoDelete, Audited, admin.ModelAdmin[Team]):
    """Teams can be added and renamed, not deleted. Limits are set in the product."""

    readonly_fields = ("order_limit",)


@admin.register(User)
class CompanyUserAdmin(NoDelete, Audited, UserAdmin[User]):
    """The built-in user admin plus company, team and role. Users cannot be deleted."""

    fieldsets = (
        *(UserAdmin.fieldsets or ()),
        (_("Company"), {"fields": ("company", "team", "role")}),
    )
    add_fieldsets = (
        *UserAdmin.add_fieldsets,
        (_("Company"), {"fields": ("company", "team", "role")}),
    )

    def user_change_password(
        self, request: HttpRequest, id: str, form_url: str = ""
    ) -> HttpResponse:
        """Record that staff set or removed a user's password. The password is never recorded."""
        with transaction.atomic():
            users = User.objects.filter(pk=id).select_related("company")
            before = users.first()
            response = super().user_change_password(request, id, form_url)
            after = users.first()
            if before and after and after.company and after.password != before.password:
                record(
                    company=after.company,
                    actor=request.user,
                    action="password changed",
                    target=after,
                )
        return response
