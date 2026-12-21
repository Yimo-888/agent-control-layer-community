"""The audit log. Entries can be added but never changed or deleted."""

from typing import Any, NoReturn

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class AppendOnlyError(Exception):
    """Raised when code tries to change or delete an audit entry."""


class AuditEntryQuerySet(models.QuerySet["AuditEntry"]):
    """A queryset that refuses bulk changes."""

    def update(self, **kwargs: Any) -> NoReturn:
        """Refuse: audit entries cannot be changed."""
        raise AppendOnlyError("Audit entries cannot be changed.")

    def delete(self) -> NoReturn:
        """Refuse: audit entries cannot be deleted."""
        raise AppendOnlyError("Audit entries cannot be deleted.")


class AuditEntry(models.Model):
    """One recorded action in a company. Create entries with `audit.services.record`."""

    company = models.ForeignKey("accounts.Company", on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    action = models.CharField(max_length=50)
    target_type = models.CharField(max_length=100)
    target_id = models.BigIntegerField()
    target_label = models.CharField(max_length=200)
    changes = models.JSONField(default=dict, encoder=DjangoJSONEncoder)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = AuditEntryQuerySet.as_manager()

    class Meta:
        ordering = ("-pk",)
        verbose_name_plural = "audit entries"
        indexes = [
            models.Index(
                fields=["company", "target_type", "target_id", "id"], name="audit_target_history"
            )
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.target_label}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Insert a new entry. Refuse to change an existing one."""
        if not self._state.adding:
            raise AppendOnlyError("Audit entries cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        """Refuse: audit entries cannot be deleted."""
        raise AppendOnlyError("Audit entries cannot be deleted.")
