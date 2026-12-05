from pathlib import Path

import pytest

from ripple_data.build import SEED_DIR
from ripple_data.cli import REPORT_DIR
from ripple_testing.goldens.core import Json
from ripple_testing.goldens.holdout_graph import rescored_holdout, stored_holdout

FROZEN_KAPPA_SUPPLIER = 0.43449475501918194
HOLDOUT_DAYS = 76
KAPPA_PREFIX = "kappa_"


def part(body: Json, *keys: str) -> Json:
    for key in keys:
        assert isinstance(body, dict)
        body = body[key]
    return body


def frozen_kappas(stored: Json) -> dict[str, Json]:
    found = part(stored, "frozen_parameters")
    assert isinstance(found, list)
    named = {str(part(p, "name")): p for p in found}
    return {
        name.removeprefix(KAPPA_PREFIX): {
            "mu": part(p, "dist", "params", "mu"),
            "sigma": part(p, "dist", "params", "sigma"),
            "n_obs": part(p, "n_obs"),
        }
        for name, p in named.items()
        if name.startswith(KAPPA_PREFIX)
    }


@pytest.mark.golden
def test_the_scored_edge_values_reproduce_the_sealed_holdout(
    frozen_database: Path, tmp_path: Path
) -> None:
    stored = stored_holdout(REPORT_DIR)
    found = rescored_holdout(frozen_database, SEED_DIR, REPORT_DIR, tmp_path)
    assert part(found, "kappa") == frozen_kappas(stored)
    assert part(found, "kappa", "supplier", "mu") == FROZEN_KAPPA_SUPPLIER
    days = part(found, "block", "result", "days")
    assert isinstance(days, list)
    assert len(days) == HOLDOUT_DAYS
    assert part(found, "block") == part(stored, "block")
