"""Routes for the approval inbox."""

from django.urls import path

from approvals import views
from approvals.models import Status

urlpatterns = [
    path("approvals/", views.ApprovalList.as_view(), name="approval-list"),
    path(
        "approvals/<int:pk>/approve/",
        views.ApprovalDecision.as_view(status=Status.APPROVED),
        name="approval-approve",
    ),
    path(
        "approvals/<int:pk>/reject/",
        views.ApprovalDecision.as_view(status=Status.REJECTED),
        name="approval-reject",
    ),
]
