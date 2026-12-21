"""Routes for the audit log."""

from django.urls import path

from audit import views

urlpatterns = [path("audit/", views.AuditList.as_view(), name="audit-list")]
