from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class IntakeConfig(AppConfig):
    """Label the Shopify section in the staff interface."""

    name = "intake"
    verbose_name = _("Intake")
