import json
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest

from ripple_contracts.judgement import FreezeManifest, SealedJudgement, seal_hash
from ripple_data.cli import judged_line
from ripple_data.errors import DataError
from ripple_data.killtest import amendment_store, dataset, forward_runner, judged_store
from ripple_data.killtest.amendment_runner import past_quantiles
from ripple_data.killtest.amendment_store import AMENDMENT_FILE, freeze_amendment
from ripple_data.killtest.blocks import GraphSource
from ripple_data.killtest.dataset import Candidate
from ripple_data.killtest.forward_runner import ForwardInputs, freeze_forward
from ripple_data.killtest.forward_store import FORWARD_FILE, fit_from_json
from ripple_data.killtest.judged import baseline_sign
from ripple_data.killtest.judged_offline import CANDIDATE_ONLY, PILOT, score_offline
from ripple_data.killtest.judged_runner import judged_inputs, run_judged
from ripple_data.killtest.judged_store import (
    JUDGED_FILE,
    SEALS_DIR,
    freeze_candidate,
    freeze_judged,
    load_manifest,
)
from ripple_testing.data_forward import HUBS, NAMES, SPLIT, forward_edges, forward_world
from ripple_testing.data_judged import (
    at,
    hub_day_pack,
    judged_set,
    seal_all,
    true_readings,
    write_seals,
)
from ripple_testing.fake_judgement import FAKE_MANIFEST

type Json = dict[str, object]


@pytest.fixture
def inputs(monkeypatch: pytest.MonkeyPatch) -> ForwardInputs:
    builder = forward_world()
    split = builder.us_index[SPLIT].date()
    monkeypatch.setattr(dataset, "REGISTERED", split)
    monkeypatch.setattr(forward_runner, "REGISTERED", split)
    sets = builder.day_sets()
    ids = sorted([h.lower() for h in HUBS] + [n.lower() for n in NAMES])
    edges = forward_edges()
    source = GraphSource(ids, edges, as_of=lambda d: edges)
    return ForwardInputs(
        builder, ids, {"ha", "hb"}, sets.development + sets.holdout, sets.forward, source
    )


@pytest.fixture
def registered(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, str]:
    first = str(freeze_forward(inputs, tmp_path / FORWARD_FILE, True, 25)["header_sha256"])
    for module in (amendment_store, judged_store):
        monkeypatch.setattr(module, "FROZEN_HEADER", first)
    freeze_amendment(tmp_path, lambda f: past_quantiles(inputs, f))
    opened = inputs.forward[0][2] - timedelta(days=1)
    moment = datetime.combine(opened, time(12), tzinfo=UTC)
    return first, freeze_judged(tmp_path, FAKE_MANIFEST, moment)


def _freeze(tmp: Path) -> FreezeManifest:
    found = load_manifest(tmp / judged_store.MANIFEST_FILE)
    assert found is not None
    return found


def _records(
    inputs: ForwardInputs, chosen: list[Candidate], freeze: FreezeManifest, tmp: Path
) -> list[SealedJudgement]:
    stored = json.loads((tmp / FORWARD_FILE).read_text("utf-8"))
    fit = fit_from_json(stored["fit"])
    items = []
    for _, hub, day in chosen:
        edges = inputs.source.edges(day)
        pack = hub_day_pack(hub, day, edges, baseline=baseline_sign(fit, hub))
        items.append((pack, judged_set(pack, true_readings([e for e in edges if e.src_id == hub]))))
    return seal_all(items, freeze)


def _run(inputs: ForwardInputs, tmp: Path, headers: tuple[str, str]) -> Json:
    return run_judged(tmp, lambda f: judged_inputs(inputs, f), headers[0], headers[1])


def _floats(body: object) -> list[float]:
    if isinstance(body, dict):
        return [v for x in body.values() for v in _floats(x)]
    if isinstance(body, list):
        return [v for x in body for v in _floats(x)]
    return [float(body)] if isinstance(body, float) else []


def test_runner_blocks_in_date_order_rejects_tampering_and_leaves_v2_files_alone(
    inputs: ForwardInputs, tmp_path: Path, registered: tuple[str, str]
) -> None:
    before = {n: (tmp_path / n).read_bytes() for n in (FORWARD_FILE, AMENDMENT_FILE)}
    days = inputs.forward[:4]
    block = _run(inputs, tmp_path, registered)
    assert judged_line(block) == f"arm J: waiting for a sealed judgement for {days[0][2]}"
    freeze = _freeze(tmp_path)
    first, third = _records(inputs, [days[0], days[2]], freeze, tmp_path)
    write_seals(tmp_path / SEALS_DIR, [first, third])
    block = _run(inputs, tmp_path, registered)
    assert block["status"] == f"waiting for a sealed judgement for {days[1][2]}"
    assert block["all_days"] == 1
    second = _records(inputs, [days[1]], freeze, tmp_path)[0]
    second = second.model_copy(update={"prev_hash": third.seal_hash})
    second = second.model_copy(update={"seal_hash": seal_hash(second)})
    fourth = _records(inputs, [days[3]], freeze, tmp_path)[0]
    fourth = fourth.model_copy(update={"prev_hash": second.seal_hash})
    fourth = fourth.model_copy(update={"seal_hash": seal_hash(fourth)})
    tampered = fourth.model_copy(
        update={"judgement_set": fourth.judgement_set.model_copy(update={"cost_usd": 0.01})}
    )
    write_seals(tmp_path / SEALS_DIR, [second, tampered])
    block = _run(inputs, tmp_path, registered)
    assert block["all_days"] == 3
    assert "fails its seal check" in str(block["status"])
    stored = json.loads((tmp_path / JUDGED_FILE).read_text("utf-8"))
    assert [r["date"] for r in stored["days"]] == [d[2].isoformat() for d in days[:3]]
    assert all(r["informed"] and "scramble" in r for r in stored["days"])
    assert {n: (tmp_path / n).read_bytes() for n in before} == before
    prices = []
    for score, hub, day in days[:3]:
        observed = inputs.builder.observe(hub, day, score)[0]
        prices += [*observed.y.tolist(), observed.hub_day.ar_hub, score]
    written = _floats(stored)
    assert not [p for p in prices for w in written if abs(p - w) < 1e-9]
    again = _run(inputs, tmp_path, registered)
    assert again["all_days"] == 3
    assert json.loads((tmp_path / JUDGED_FILE).read_text("utf-8"))["days"] == stored["days"]


def test_pilot_scoring_refuses_under_a_candidate_manifest_and_runs_once(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = str(freeze_forward(inputs, tmp_path / FORWARD_FILE, True, 5)["header_sha256"])
    monkeypatch.setattr(judged_store, "FROZEN_HEADER", first)
    now = datetime(2027, 1, 1, tzinfo=UTC)
    freeze_candidate(tmp_path, FAKE_MANIFEST, now)
    stored = json.loads((tmp_path / FORWARD_FILE).read_text("utf-8"))
    judged = judged_inputs(inputs, stored)
    chosen = sorted(inputs.past, key=lambda c: c[2])[-2:]
    with pytest.raises(DataError, match=CANDIDATE_ONLY):
        score_offline(tmp_path, PILOT, judged, chosen)
    candidate = load_manifest(tmp_path / judged_store.CANDIDATE_FILE)
    assert candidate is not None
    write_seals(tmp_path / PILOT.seals_dir, _records(inputs, chosen, candidate, tmp_path))
    freeze_judged(tmp_path, FAKE_MANIFEST, now)
    with pytest.raises(DataError, match="no longer frozen"):
        freeze_candidate(tmp_path, FAKE_MANIFEST, now)
    body = score_offline(tmp_path, PILOT, judged, chosen)
    assert body["heading"] == "Pilot (8 days, not a verdict, cannot support any claim)"
    assert at(body, "summary", "j_vs_b1", "verdict") == "INCONCLUSIVE"
    with pytest.raises(DataError, match="scored once"):
        score_offline(tmp_path, PILOT, judged, chosen)
