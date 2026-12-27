"""Token arithmetic shared by the server and the standalone evaluation CLI."""

from collections.abc import Mapping
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from runtime.models import ModelPrice

# https://developers.openai.com/api/docs/pricing
# https://platform.claude.com/docs/en/about-claude/pricing#long-context-pricing
CONTEXT_THRESHOLDS = {"openai": 272_000, "anthropic": 100_000}


# Canonical duration labels are shared by rate cards, forms and usage accounting.
WRITE_DURATIONS = ("5m", "30m", "1h", "12h")


def rate_text(rate: Decimal) -> str:
    """Keep USD per million exact in JSON without floats or exponent notation."""
    return format(rate.normalize(), "f") if rate else "0"


def _sum_rates(*items: tuple[int, Decimal | None]) -> Decimal | None:
    if any(tokens < 0 for tokens, _ in items):
        raise ValueError("Negative token count")
    amount = Decimal(0)
    for tokens, rate in items:
        if tokens:
            if rate is None:
                return None
            amount += tokens * rate
    return amount / 1_000_000


def calculate_cost(
    *,
    uncached_input: int,
    output: int,
    input_price: Decimal | None,
    output_price: Decimal | None,
    cache_read: int = 0,
    cache_write: int = 0,
    cache_read_price: Decimal | None = None,
    cache_write_price: Decimal | None = None,
) -> Decimal | None:
    """Return USD, or None if a nonzero token category has no rate per million."""
    return _sum_rates(
        (uncached_input, input_price),
        (cache_read, cache_read_price),
        (cache_write, cache_write_price),
        (output, output_price),
    )


def calculate_request_cost(
    price: "ModelPrice",
    *,
    uncached_input: int,
    cache_read: int,
    cache_write_tokens: Mapping[str, int],
    output: int,
) -> Decimal | None:
    """Price disjoint usage buckets at one rate set for the entire request."""
    if any(count < 0 for count in cache_write_tokens.values()):
        raise ValueError("Negative token count")
    if any(count and ttl not in WRITE_DURATIONS for ttl, count in cache_write_tokens.items()):
        return None
    # Both providers count all prompt tokens, including hits and new writes.
    # Output is billed in the selected tier but never contributes to the threshold.
    inputs = uncached_input + cache_read + sum(cache_write_tokens.values())
    threshold = price.context_threshold
    if threshold is not None and CONTEXT_THRESHOLDS.get(price.provider) != threshold:
        return None
    long = threshold is not None and inputs > threshold
    rates = price.long_cache_write_prices if long else price.cache_write_prices
    writes = [
        (count, Decimal(rates[ttl]) if ttl in rates else None)
        for ttl, count in cache_write_tokens.items()
    ]
    return _sum_rates(
        (uncached_input, price.long_input_price if long else price.input_price),
        (cache_read, price.long_cache_read_price if long else price.cache_read_price),
        *writes,
        (output, price.long_output_price if long else price.output_price),
    )
