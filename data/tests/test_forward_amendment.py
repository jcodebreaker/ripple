import json
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pytest

from ripple_contracts.enums import ClaimUnit, SlotKind, SourceTier, VerifierResult
from ripple_contracts.evidence import scored_evidence
from ripple_contracts.models import Claim, Document, Edge, Evidence
from ripple_data.errors import DataError
from ripple_data.killtest import amendment_store, dataset, forward_runner
from ripple_data.killtest.amendment_runner import past_quantiles, recorder
from ripple_data.killtest.amendment_store import (
    AMENDMENT_FILE,
    freeze_amendment,
    load_amendment,
    run_amendment,
)
from ripple_data.killtest.blocks import GraphSource
from ripple_data.killtest.forward_runner import ForwardInputs, freeze_forward, run_forward
from ripple_data.killtest.forward_store import FORWARD_FILE, stored_rows
from ripple_data.killtest.models import DayObs, FloatArray, HubDay
from ripple_data.killtest.rendering import render_markdown
from ripple_data.killtest.shadow import blends, empirical_beta
from ripple_data.killtest.shadow_stats import holm, range_losses
from ripple_testing.data_forward import HUBS, NAMES, SPLIT, forward_edges, forward_world

type Json = dict[str, object]

TEXT = "Our supplier ships wafers to the hub every quarter."
REPORTS = Path(__file__).resolve().parents[1] / "reports"


class FakeEvidence:
    def __init__(self, edges: list[Edge]) -> None:
        self.bad = {f"c-{edges[0].edge_id}": "no such words", f"c-{edges[1].edge_id}": ""}

    def document_text(self, doc_id: str) -> str:
        return TEXT

    def evidence(self, evidence_ids: list[str]) -> list[Evidence]:
        return [self._one(i) for i in evidence_ids]

    def _one(self, claim_id: str) -> Evidence:
        stamp = datetime(2026, 1, 1, tzinfo=UTC)
        quote = self.bad.get(claim_id, "ships wafers to the hub") or "ships wafers"
        result = VerifierResult.FAILED if self.bad.get(claim_id) == "" else VerifierResult.EXACT
        claim = Claim(
            claim_id=claim_id,
            doc_id="d1",
            span_start=0,
            span_end=1,
            quote=quote,
            slot_kind=SlotKind.EDGE_EXISTS,
            subject_id="ha",
            unit=ClaimUnit.TEXT,
            extractor_model="seed",
            verifier_result=result,
            created_at=stamp,
        )
        document = Document(
            doc_id="d1",
            url="https://www.sec.gov/x",
            title="x",
            publisher="x",
            tier=SourceTier.FILING,
            published_at=date(2025, 12, 1),
            fetched_at=stamp,
            sha256="0" * 64,
            storage_path="x",
        )
        return scored_evidence(claim, document)


@pytest.fixture
def inputs(monkeypatch: pytest.MonkeyPatch) -> ForwardInputs:
    builder = forward_world()
    split = builder.us_index[SPLIT].date()
    monkeypatch.setattr(dataset, "REGISTERED", split)
    monkeypatch.setattr(forward_runner, "REGISTERED", split)
    sets = builder.day_sets()
    ids = sorted([h.lower() for h in HUBS] + [n.lower() for n in NAMES])
    edges = [e.model_copy(update={"evidence_ids": [f"c-{e.edge_id}"]}) for e in forward_edges()]
    source = GraphSource(ids, edges, as_of=lambda d: edges)
    return ForwardInputs(
        builder, ids, {"ha", "hb"}, sets.development + sets.holdout, sets.forward, source
    )


def _register(inputs: ForwardInputs, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    first = str(freeze_forward(inputs, tmp / FORWARD_FILE, True, 5)["header_sha256"])
    monkeypatch.setattr(amendment_store, "FROZEN_HEADER", first)
    return first, freeze_amendment(tmp, lambda f: past_quantiles(inputs, f))


def _amend(inputs: ForwardInputs, tmp: Path, headers: tuple[str, str]) -> str:
    fake = FakeEvidence(inputs.source.current)
    return json.dumps(run_amendment(tmp, lambda f: recorder(inputs, fake, f), *headers))


def _p_not_worse(gains: FloatArray) -> float:
    rng = np.random.default_rng(20261204)
    picks = rng.integers(0, gains.size, size=(10_000, gains.size))
    return float(np.mean(gains[picks].mean(axis=1) > -0.05))


def test_v2_2_rules_on_synthetic_forward_days(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _register(inputs, tmp_path, monkeypatch)
    assert json.loads(_amend(inputs, tmp_path, headers))["scored_days"] == 0
    forward = json.loads(json.dumps(run_forward(inputs, tmp_path / FORWARD_FILE, True, headers[0])))
    before = (tmp_path / FORWARD_FILE).read_bytes()
    body = json.loads(_amend(inputs, tmp_path, headers))
    assert (tmp_path / FORWARD_FILE).read_bytes() == before
    again = run_forward(inputs, tmp_path / FORWARD_FILE, True, headers[0])
    assert json.loads(json.dumps(again)) == forward
    rows = json.loads(before)["days"]
    days = sorted((r for r in rows if not r.get("thin")), key=lambda r: r["date"])[:20]
    a = body["checkpoints"]["20"]["option_a"]
    gains = np.array([d["spearman"]["M"] - d["spearman"]["B1"] for d in days])
    assert a["bootstrap_p_not_worse_by_margin"] == pytest.approx(_p_not_worse(gains), abs=2e-4)
    edges = len(inputs.source.current)
    assert a["links_shown"] == 20 * edges
    assert a["quote_backed_share"] == pytest.approx((edges - 2) / edges, abs=1e-4)
    assert a["verdict"] == "FAIL"
    covered = total = 0
    for d in days:
        y, base = np.array(d["range"]["y"]), d["range"]["baseline"]
        covered += int(np.sum((np.array(base["low"]) <= y) & (y <= np.array(base["high"]))))
        total += y.size
    sector = body["checkpoints"]["20"]["sector_ranges"]
    assert (sector["name_days"], sector["coverage_80"]) == (total, round(covered / total, 4))
    stored = json.loads((tmp_path / AMENDMENT_FILE).read_text("utf-8"))["days"]
    assert [r["date"] for r in stored] == [r["date"] for r in rows if not r.get("thin")]
    for row, day in zip(stored, days, strict=False):
        assert row["shadow"]["spearman"]["B1"] == pytest.approx(day["spearman"]["B1"], abs=1e-6)
    assert set(body["checkpoints"]["20"]["shadow"]["holm"]) == {
        "S1_range_pinball_skill",
        "S2_c1_not_worse_than_b1",
        "S3_b2_beats_b3",
        "S4_c1_beats_b3",
    }
    assert all(r["recorded_at"].endswith("+00:00") for r in stored)
    text = render_markdown({"forward_v2_2": body})
    assert "Forward amendment (version 2.2" in text
    assert "never supports saying that Ripple predicts better" in text
    assert "Forward amendment" not in render_markdown({"forward_v2_2": {}})


def test_v2_2_is_registered_once_and_only_before_the_first_forward_day(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _register(inputs, tmp_path, monkeypatch)
    with pytest.raises(DataError, match="registered once"):
        freeze_amendment(tmp_path, lambda f: past_quantiles(inputs, f))
    with pytest.raises(DataError, match="not the pinned"):
        load_amendment(tmp_path / AMENDMENT_FILE)
    run_forward(inputs, tmp_path / FORWARD_FILE, True, headers[0])
    (tmp_path / AMENDMENT_FILE).unlink()
    with pytest.raises(DataError, match="never recreated"):
        _amend(inputs, tmp_path, headers)
    with pytest.raises(DataError, match="before the first forward day"):
        freeze_amendment(tmp_path, lambda f: past_quantiles(inputs, f))
    assert not (tmp_path / AMENDMENT_FILE).exists()


def test_v2_2_refuses_drifted_rules_or_percentiles(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _register(inputs, tmp_path, monkeypatch)
    monkeypatch.setattr(amendment_store, "rules_json", lambda: {"changed": True})
    with pytest.raises(DataError, match="differ from the code"):
        load_amendment(tmp_path / AMENDMENT_FILE, headers[1])
    (tmp_path / AMENDMENT_FILE).unlink()
    with pytest.raises(DataError, match="percentiles differ"):
        freeze_amendment(tmp_path, lambda f: {"q80": {}, "past_name_days": 0})


def test_committed_v2_2_file_is_pinned_and_amends_the_untouched_v2_1_file() -> None:
    store = load_amendment(REPORTS / AMENDMENT_FILE)
    assert store is not None
    amends = store["amends"]
    assert isinstance(amends, dict)
    assert amends["file_sha1"] == "ca2b703e156334ef5568dd58f4bfdc7b4c1953fb"
    assert store["registered_on"] == "2026-12-05"
    forward = json.loads((REPORTS / FORWARD_FILE).read_text("utf-8"))
    scored = [r for r in forward["days"] if not r.get("thin")]
    assert len(stored_rows(store)) == len(scored)


def _day(names: tuple[str, ...], y: list[float], beta: list[float], move: float) -> DayObs:
    size = len(names)
    return DayObs(
        HubDay("ha", date(2026, 1, 1), 3.0, move, 0.0),
        names,
        np.array(y),
        np.array(beta),
        np.zeros(size),
        np.zeros(size, dtype=np.bool_),
        np.zeros(size, dtype=np.bool_),
    )


def test_shadow_arms_and_holm_by_hand() -> None:
    today = _day(("a", "b"), [0.0, 0.0], [1.0, 2.0], 0.1)
    prior = [_day(("a",), [0.04], [0.0], 0.02), _day(("a", "b"), [-0.01, 0.03], [0, 0], -0.01)]
    b3, count = empirical_beta(today, prior, 0.5)
    slope_a = (0.04 * 0.02 + 0.01 * 0.01) / (0.02**2 + 0.01**2)
    slope_b = (0.03 * -0.01) / 0.01**2
    expected = [(2 * slope_a + 5 * 0.5) / 7 * 0.1, (1 * slope_b + 5 * 1.0) / 6 * 0.1]
    assert count == 2
    assert b3 == pytest.approx(expected)
    mixed = blends(np.array([1.0, 2.0, 3.0]), np.array([0.0, 0.0, 3.0]))
    z = np.array([-1.0, 0.0, 1.0]) * np.sqrt(1.5)
    link = (np.array([0.0, 0.0, 3.0]) - 1.0) / np.sqrt(2.0)
    assert mixed["C1_0.5"] == pytest.approx(z + 0.5 * link)
    assert blends(np.array([1.0, 2.0]), np.zeros(2))["C1_1"] == pytest.approx([-1.0, 1.0])
    found = holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": None})
    assert {k: (v["p_holm"], v["rejected"]) for k, v in found.items()} == {
        "a": (0.04, True),
        "b": (0.09, True),
        "c": (0.09, True),
        "d": (1.0, False),
    }


def test_pinball_recovers_centre_and_sigma_from_the_p40_range() -> None:
    q80, q5 = [-1.0, 2.0], [-3.0, -1.0, 0.5, 2.0, 4.0]
    centre, sigma, y = np.array([0.1, -0.2]), np.array([0.5, 2.0]), np.array([0.3, -5.0])
    part = {"low": list(centre + sigma * q80[0]), "high": list(centre + sigma * q80[1])}
    row: Json = {"range": {"y": list(y), "model": part, "baseline": part}}
    model, _, counts = range_losses(
        [row], {"model": q80, "baseline": q80}, {"model": q5, "baseline": q5}
    )
    expected = 0.0
    for lv, z in zip((0.05, 0.10, 0.50, 0.90, 0.95), q5, strict=True):
        error = y - (centre + sigma * z)
        expected += float(np.maximum(lv * error, (lv - 1) * error).sum()) / 5
    assert counts.tolist() == [2.0]
    assert model[0] == pytest.approx(expected)
