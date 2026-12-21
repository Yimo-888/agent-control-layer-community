"""The audit log page."""

from django.db.models import QuerySet
from django.views.generic import ListView

from accounts.views import CompanyMixin
from audit.models import AuditEntry


class AuditList(CompanyMixin, ListView[AuditEntry]):
    """Show the company's audit entries, newest first. Admins only."""

    model = AuditEntry
    paginate_by = 50

    def get_queryset(self) -> QuerySet[AuditEntry]:
        """Load each entry's actor in the same query."""
        return super().get_queryset().select_related("actor")
