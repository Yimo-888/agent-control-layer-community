"""The approval inbox: list pending approvals, approve and reject."""

from typing import Any

from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.views import View
from django.views.generic import ListView
from django.views.generic.detail import SingleObjectMixin

from accounts.views import CompanyMixin
from approvals.models import Approval, Status
from approvals.services import AlreadyDecidedError, may_decide, may_open_inbox, resolve


class ApprovalList(CompanyMixin, ListView[Approval]):
    """Show the company's pending approvals, oldest first. Admins and approvers only."""

    admin_only = False
    model = Approval
    paginate_by = 50

    def test_func(self) -> bool:
        """Keep viewers out of the inbox."""
        return super().test_func() and may_open_inbox(self.request.user)

    def get_queryset(self) -> QuerySet[Approval]:
        """Load each pending approval's agent in the same query."""
        return super().get_queryset().filter(status=Status.PENDING).select_related("agent")

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Tell the template which approvals this user may approve."""
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context["approvable"] = {
            approval.pk
            for approval in context["object_list"]
            if may_decide(user, approval, Status.APPROVED)
        }
        return context


class ApprovalDecision(CompanyMixin, SingleObjectMixin[Approval], View):
    """Approve or reject one of the company's approvals. The route sets `status`.

    Open to every role of the company; `resolve` refuses the users who may not decide.
    """

    admin_only = False
    model = Approval
    status = Status.REJECTED

    def post(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Record the decision and go back to the inbox. A second decision gets 409."""
        try:
            resolve(self.get_object(), self.status, request.user)
        except AlreadyDecidedError as error:
            return HttpResponse(str(error), status=409, content_type="text/plain; charset=utf-8")
        return redirect("approval-list")
