"""URL routes for Shopify webhooks."""

from django.urls import path

from intake.views import OrderWebhook

urlpatterns = [
    path("shopify/webhooks/orders/", OrderWebhook.as_view(), name="shopify-orders"),
]
