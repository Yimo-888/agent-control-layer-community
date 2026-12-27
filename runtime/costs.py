"""Token arithmetic shared by the server and the standalone evaluation CLI."""

from decimal import Decimal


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
    amount = Decimal(0)
    for tokens, rate in (
        (uncached_input, input_price),
        (cache_read, cache_read_price),
        (cache_write, cache_write_price),
        (output, output_price),
    ):
        if tokens < 0:
            raise ValueError("Negative token count")
        if tokens:
            if rate is None:
                return None
            amount += tokens * rate
    return amount / 1_000_000
