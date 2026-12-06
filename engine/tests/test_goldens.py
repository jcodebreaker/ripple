from pathlib import Path

import pytest
from engine_support import mean_mode

from ripple_contracts.models import ScenarioSpec
from ripple_testing.goldens.core import Json, check_golden
from ripple_testing.goldens.engine import engine_golden, variant_golden, variants

GOLDENS = Path(__file__).parent / "goldens"


@pytest.mark.golden
def test_engine_outputs_match_the_goldens(any_spec: ScenarioSpec, update_goldens: bool) -> None:
    path = GOLDENS / f"{any_spec.shock.shock_class}.json"
    problems = check_golden(
        path, {**engine_golden(any_spec), "mean_mode": mean_mode(any_spec)}, update_goldens
    )
    assert not problems, "\n".join(problems)


@pytest.mark.golden
def test_fallback_and_clipped_scale_outputs_match_the_golden(
    key_spec: ScenarioSpec, cut_spec: ScenarioSpec, update_goldens: bool
) -> None:
    found: Json = {
        name: {**variant_golden(spec), "mean_mode": mean_mode(spec)}
        for name, spec in variants(key_spec, cut_spec).items()
    }
    problems = check_golden(GOLDENS / "variants.json", found, update_goldens)
    assert not problems, "\n".join(problems)
