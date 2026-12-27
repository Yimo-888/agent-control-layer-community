"""Compare two runs with the same case IDs and exact expected outcomes."""

import argparse
import json
import math
from decimal import Decimal
from pathlib import Path
from statistics import median

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from config.language import console_translation
from runtime.costs import calculate_cost


class Observation(BaseModel):
    """One redacted result from an agent or a trusted grader."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    outcome: str
    ms: int = Field(ge=0)
    inputs: int = Field(ge=0)
    outputs: int = Field(ge=0)


def score(cases: dict[str, str], results: bytes, rates: list[Decimal]) -> str:
    """Report accuracy, nearest-rank p95, usage and estimated single-model cost."""
    _ = console_translation()
    rows = TypeAdapter(dict[str, Observation]).validate_json(results)
    if not cases or rows.keys() != cases.keys():
        raise ValueError(_("Expected one result per case, with the same IDs"))
    if len(rates) != 2 or any(not rate.is_finite() or rate < 0 for rate in rates):
        raise ValueError(_("Supply two nonnegative USD prices per million tokens"))
    misses = [key for key, expected in cases.items() if rows[key].outcome != expected]
    times = sorted(row.ms for row in rows.values())
    inputs = sum(row.inputs for row in rows.values())
    outputs = sum(row.outputs for row in rows.values())
    cost = calculate_cost(
        uncached_input=inputs, output=outputs, input_price=rates[0], output_price=rates[1]
    )
    n = len(rows)
    return (
        f"{n - len(misses)}/{n} {_('passed')} ({1 - len(misses) / n:.1%}) | "
        f"{_('median')} {median(times):g} ms | p95 {times[math.ceil(n * 0.95) - 1]} ms | "
        f"{inputs + outputs} tokens | USD {cost:.6f} | "
        f"{_('misses')} {', '.join(misses) or _('none')}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("reports", type=Path, nargs=2)
    parser.add_argument("--per-million", type=Decimal, nargs=2, required=True)
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text())
    for path in args.reports:
        print(path.name, score(cases, path.read_bytes(), args.per_million))
