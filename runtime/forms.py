"""Company price form. All times are UTC and blank rates mean unknown."""

from decimal import Decimal
from functools import partial
from typing import Any

from django import forms
from django.utils import timezone
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from runtime.costs import CONTEXT_THRESHOLDS, WRITE_DURATIONS, rate_text
from runtime.models import LONG_RATES
from runtime.schema import LABEL_PATTERN, MODEL_PATTERN

_rate = partial(
    forms.DecimalField, max_digits=12, decimal_places=6, min_value=Decimal(0), required=False
)


class PriceForm(forms.Form):
    """Accept a new version. Never expose owner, currency or source as writable fields."""

    provider = forms.RegexField(regex=LABEL_PATTERN, label=_("Provider"))
    model = forms.RegexField(regex=MODEL_PATTERN, label=_("Model"))
    input_price = _rate(label=_("Input"))
    output_price = _rate(label=_("Output"))
    cache_read_price = _rate(label=_("Cache read"))
    cache_write_price = _rate(label=_("Cache write (duration unspecified)"))
    long_input_price = _rate(label=_("Long context input"))
    long_output_price = _rate(label=_("Long context output"))
    long_cache_read_price = _rate(label=_("Long context cache read"))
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

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Offer the same durations for both sets of rates."""
        super().__init__(*args, **kwargs)
        for prefix, label in (("", _("Cache write")), ("long_", _("Long context cache write"))):
            for ttl in WRITE_DURATIONS:
                self.fields[f"{prefix}cache_write_{ttl}_price"] = _rate(
                    label=format_lazy("{} · {}", label, ttl)
                )
        self.order_fields(
            [
                "provider",
                "model",
                "input_price",
                "output_price",
                "cache_read_price",
                "cache_write_price",
                *(f"cache_write_{ttl}_price" for ttl in WRITE_DURATIONS),
                *LONG_RATES,
                *(f"long_cache_write_{ttl}_price" for ttl in WRITE_DURATIONS),
            ]
        )

    def clean(self) -> dict[str, Any]:
        """Reject empty price cards and inverted time ranges."""
        data = self.cleaned_data
        data["effective_from"] = data.get("effective_from") or timezone.now()
        if data.get("effective_to") and data["effective_to"] <= data["effective_from"]:
            raise forms.ValidationError(_("The end must be after the start."))
        if not any(value is not None for key, value in data.items() if key.endswith("_price")):
            raise forms.ValidationError(_("Enter at least one rate."))
        for prefix in ("", "long_"):
            prices = {}
            for ttl in WRITE_DURATIONS:
                value = data.pop(f"{prefix}cache_write_{ttl}_price", None)
                if value is not None:
                    prices[ttl] = rate_text(value)
            data[prefix + "cache_write_prices"] = prices
        if data["long_cache_write_prices"] or any(
            data.get(name) is not None for name in LONG_RATES
        ):
            threshold = CONTEXT_THRESHOLDS.get(data.get("provider", ""))
            if not threshold:
                raise forms.ValidationError(_("No context rule for this provider."))
            data["context_threshold"] = threshold
        if data.get("cache_write_price") is not None and (
            data["cache_write_prices"] or data["long_cache_write_prices"]
        ):
            raise forms.ValidationError(_("Choose either unspecified or duration-specific writes."))
        return data
