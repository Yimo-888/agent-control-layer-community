import json
from decimal import Decimal
from pathlib import Path

import pytest

from evals.compare import score

ROOT = Path(__file__).parents[1] / "evals"
RATES = [Decimal(1), Decimal(4)]


def test_fixture_scores() -> None:
    cases = json.loads((ROOT / "cases.json").read_text())
    before = score(cases, (ROOT / "before.json").read_bytes(), RATES)
    after = score(cases, (ROOT / "after.json").read_bytes(), RATES)
    assert "2/4 passed" in before and "p95 500 ms" in before and "trace.catalog_access" in before
    assert "4/4 passed" in after and "360 tokens" in after and "USD 0.000540" in after


def test_mismatched_reports_are_rejected() -> None:
    with pytest.raises(ValueError, match="same IDs"):
        score({"missing": "ok"}, (ROOT / "after.json").read_bytes(), RATES)
