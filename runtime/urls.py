"""Connection management, review inbox and service endpoint."""

from django.urls import path

from runtime import api, views

urlpatterns = [
    path("api/v1/runs/<uuid:trace>/", api.endpoint),
    path("agents/<int:pk>/connection/", views.Settings.as_view(), name="runtime-settings"),
    path("model-prices/", views.Prices.as_view(), name="runtime-prices"),
    path("dashboard/", views.Dashboard.as_view(), name="runtime-dashboard"),
    path("runs/", views.Runs.as_view(), name="runtime-runs"),
    path("runs/<int:pk>/", views.Detail.as_view(), name="runtime-detail"),
]
