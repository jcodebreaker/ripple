import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from ripple_contracts.enums import EdgeType
from ripple_data.errors import DataError
from ripple_data.killtest import forward_store
from ripple_data.killtest.forward import forward_verdict
from ripple_data.killtest.forward_store import fit_from_json
from ripple_data.killtest.graph import build_graph
from ripple_data.killtest.matched import Bands, make_bands, matched_mappings
from ripple_data.killtest.models import DayObs, HubDay
from ripple_data.killtest.ranges import Centres, centres, interval_score, quantiles, range_test
from ripple_testing.data import make_edge


def test_bands_cut_equal_counts_and_place_late_entities() -> None:
    betas = {f"e{i}": float(b) for i, b in enumerate([0.9, 0.1, 0.5, 0.3, 0.7, 0.2, 0.8, 0.4, 0.6])}
    betas["missing"] = math.nan
    bands = make_bands(betas, "2026-12-04")
    assert bands.cut_points == (0.3, 0.6)
    assert bands.groups() == [["e1", "e3", "e5"], ["e2", "e7", "e8"], ["e0", "e4", "e6"]]
    assert "missing" not in bands.members
    grown = bands.extended(["e1", "late", "none"], {"late": 0.45, "none": math.nan}.__getitem__)
    assert grown.members["late"] == 1
    assert "none" not in grown.members
    assert Bands.from_json(bands.to_json()) == bands


def test_matched_mappings_permute_within_bands_only() -> None:
    bands = make_bands({f"e{i}": float(i) for i in range(9)}, "2026-12-04")
    mappings = matched_mappings(bands, 50)
    assert mappings == matched_mappings(bands, 50)
    assert mappings != matched_mappings(bands, 50, seed=1)
    groups = [set(g) for g in bands.groups()]
    for mapping in mappings:
        for source, target in mapping.items():
            assert any(source in g and target in g for g in groups)
        assert sorted(mapping.values()) == sorted(mapping)


def test_interval_score_hand_cases() -> None:
    low, high = np.array([0.0, 0.0, 0.0]), np.array([1.0, 1.0, 1.0])
    y = np.array([0.5, -0.5, 3.0])
    assert interval_score(low, high, y).tolist() == pytest.approx([1.0, 6.0, 21.0])


def _row(y: list[float], low: list[float], high: list[float], base: float) -> dict[str, object]:
    model = interval_score(np.array(low), np.array(high), np.array(y)).tolist()
    return {
        "y": y,
        "model": {"low": low, "high": high, "score": model},
        "baseline": {"score": [base] * len(y)},
    }


def test_range_test_needs_100_name_days_coverage_and_a_better_score() -> None:
    covered = _row([0.5] * 8 + [2.0] * 2, [0.0] * 10, [1.0] * 10, 9.0)
    few = range_test([covered] * 9)
    assert few["verdict"] == "INCONCLUSIVE"
    assert few["name_days"] == 90
    enough = range_test([covered] * 12)
    assert enough["verdict"] == "PASS"
    assert enough["coverage_80"] == pytest.approx(0.8)
    assert enough["share_of_resamples_better"] == 1.0
    worse = range_test([_row([0.5] * 8 + [2.0] * 2, [0.0] * 10, [1.0] * 10, 1.0)] * 12)
    assert worse["verdict"] == "FAIL"
    too_wide = range_test([_row([0.5] * 10, [0.0] * 10, [1.0] * 10, 9.0)] * 12)
    assert too_wide["coverage_80"] == 1.0
    assert too_wide["verdict"] == "FAIL"
    empty = range_test([])
    assert empty["verdict"] == "INCONCLUSIVE"
    assert empty["coverage_80"] is None


def test_forward_pass_and_marginal_need_the_matched_placebo() -> None:
    assert forward_verdict("PASS", 0.01) == "PASS"
    assert forward_verdict("PASS", 0.2) == "FAIL"
    assert forward_verdict("MARGINAL", 0.06) == "FAIL"
    assert forward_verdict("MARGINAL", math.nan) == "FAIL"
    assert forward_verdict("INCONCLUSIVE", 0.9) == "INCONCLUSIVE"


def test_a_beta_on_a_cut_point_stays_in_the_lower_band() -> None:
    bands = Bands("2026-12-04", (0.3, 0.6), {}, {})
    assert [bands.band_of(b) for b in (0.29, 0.3, 0.31, 0.6, 0.61)] == [0, 0, 1, 1, 2]


def _centres(z_model: list[float], z_base: list[float]) -> Centres:
    size = len(z_model)
    sigma = np.full(size, 2.0)
    return Centres(
        names=tuple(f"n{i}" for i in range(size)),
        y=np.zeros(size),
        model=-sigma * np.array(z_model),
        baseline=-sigma * np.array(z_base),
        sigma=sigma,
    )


def test_range_percentiles_are_the_10th_and_90th() -> None:
    z = [float(v) for v in range(101)]
    found = quantiles([_centres(z, [v / 2 for v in z])])
    assert found["model"] == pytest.approx([10.0, 90.0])
    assert found["baseline"] == pytest.approx([5.0, 45.0])
    assert quantiles([])["model"][0] != quantiles([])["model"][0]


def test_range_centres_keep_the_supplier_channel_out_of_the_baseline() -> None:
    ids = ["h", "a", "b", "c"]
    graph = build_graph(ids, [make_edge("h", "a", EdgeType.SUPPLIER, 0.5, 0.9)], 1.0)
    day = DayObs(
        hub_day=HubDay("h", date(2026, 12, 7), 4.0, 2.0, 0.5),
        names=("a", "b", "c"),
        y=np.array([1.0, 0.2, 0.3]),
        beta_theme=np.array([0.5, 0.4, 0.3]),
        theta_target=np.zeros(3),
        asian=np.zeros(3, dtype=np.bool_),
        hub_name=np.zeros(3, dtype=np.bool_),
    )
    fit = fit_from_json({"kappa": {"supplier": 0.8}, "phi": {"h": 0.25}, "n_days": 1})
    found = centres(day, graph, fit, np.array([1.0, 1.0, math.nan]))
    assert found.names == ("a",)
    feature = graph.first_hop("h", ("a",))["supplier"][0]
    assert feature > 0
    assert found.baseline[0] == pytest.approx(0.5 * 0.25 * 2.0)
    assert found.model[0] == pytest.approx(0.5 * 0.25 * 2.0 + 0.8 * feature * 2.0)


def _rows_with(bases: list[float]) -> list[dict[str, object]]:
    return [_row([0.5] * 8 + [2.0] * 2, [0.0] * 10, [1.0] * 10, b) for b in bases]


def test_range_test_needs_90_percent_of_resamples_strictly_better() -> None:
    mixed = range_test(_rows_with([3.1] * 8 + [2.85] * 4))
    assert mixed["coverage_80"] == pytest.approx(0.8)
    assert 0.5 < float(str(mixed["share_of_resamples_better"])) < 0.9
    assert mixed["verdict"] == "FAIL"
    tied = range_test(_rows_with([3.0] * 12))
    assert tied["share_of_resamples_better"] == 0.0
    assert tied["verdict"] == "FAIL"
    better = range_test(_rows_with([3.1] * 12))
    assert better["verdict"] == "PASS"


def test_a_failed_save_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("ripple_data.killtest.forward_store.os.replace", broken)
    with pytest.raises(OSError, match="disk full"):
        forward_store.save_store(tmp_path / "store.json", {"days": []})
    assert list(tmp_path.iterdir()) == []


COMMITTED_FORWARD = Path(__file__).resolve().parent.parent / "reports" / forward_store.FORWARD_FILE


def test_committed_forward_store_matches_the_pinned_header() -> None:
    assert forward_store.load_store(COMMITTED_FORWARD) is not None


@pytest.mark.parametrize(
    "key", ["fit", "range_quantiles", "bands", "past_days", "created_at", "placebo", "final_day"]
)
def test_every_frozen_header_field_is_pinned(tmp_path: Path, key: str) -> None:
    store = json.loads(COMMITTED_FORWARD.read_text("utf-8"))
    store[key] = {"changed": key}
    path = tmp_path / forward_store.FORWARD_FILE
    path.write_text(json.dumps(store), "utf-8")
    with pytest.raises(DataError, match="not the pinned"):
        forward_store.load_store(path)
