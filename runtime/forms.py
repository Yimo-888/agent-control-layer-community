"""Company price form. All times are UTC and blank rates mean unknown."""

from decimal import Decimal
from typing import Any

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from runtime.schema import LABEL_PATTERN, MODEL_PATTERN


class PriceForm(forms.Form):
    """Accept a new version. Never expose owner, currency or source as writable fields."""

    provider = forms.RegexField(regex=LABEL_PATTERN, label=_("Provider"))
    model = forms.RegexField(regex=MODEL_PATTERN, label=_("Model"))
    input_price = forms.DecimalField(
        label=_("Input"), max_digits=12, decimal_places=6, min_value=Decimal(0), required=False
    )
    output_price = forms.DecimalField(
        label=_("Output"), max_digits=12, decimal_places=6, min_value=Decimal(0), required=False
    )
    cache_read_price = forms.DecimalField(
        label=_("Cache read"), max_digits=12, decimal_places=6, min_value=Decimal(0), required=False
    )
    cache_write_price = forms.DecimalField(
        label=_("Cache write"),
        max_digits=12,
        decimal_places=6,
        min_value=Decimal(0),
        required=False,
    )
    effective_from = forms.DateTimeField(
        label=_("Effective from (UTC)"),
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    effective_to = forms.DateTimeField(
        label=_("Effective to (UTC)"),
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )

    def clean(self) -> dict[str, Any]:
        """Reject empty price cards and inverted time ranges."""
        data = self.cleaned_data
        data["effective_from"] = data.get("effective_from") or timezone.now()
        if data.get("effective_to") and data["effective_to"] <= data["effective_from"]:
            raise forms.ValidationError(_("The end must be after the start."))
        if not any(value is not None for key, value in data.items() if key.endswith("_price")):
            raise forms.ValidationError(_("Enter at least one rate."))
        return data
