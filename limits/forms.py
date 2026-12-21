"""Form for the limit settings screen."""

from decimal import Decimal
from typing import Any

from django import forms
from django.utils.translation import gettext_lazy as _


class LimitForm(forms.Form):
    """Choose a level and give its limit in USD. An empty amount removes the limit.

    An order above the limit always goes to approval, so the form has no option for it.
    """

    order_limit = forms.DecimalField(
        label=_("Order limit (USD)"),
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        required=False,
    )

    def __init__(self, *args: Any, levels: list[tuple[str, str]], **kwargs: Any) -> None:
        """Offer only the given levels, as (value, label) pairs."""
        super().__init__(*args, **kwargs)
        self.fields["level"] = forms.ChoiceField(choices=levels, label=_("Level"))
        self.order_fields(["level", "order_limit"])
