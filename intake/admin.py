"""Django admin for platform staff: connect a Shopify shop to a company and an agent."""

from django.contrib import admin

from accounts.admin import Audited, NoDelete
from intake.models import Shop


@admin.register(Shop)
class ShopAdmin(NoDelete, Audited, admin.ModelAdmin[Shop]):
    """Shops can be added and changed, not deleted. Every change is audited."""
