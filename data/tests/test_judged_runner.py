import json
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest

from ripple_contracts.judgement import FreezeManifest, SealedJudgement, manifest_hash, seal_hash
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
from ripple_data.killtest.judged_offline import (
    CANDIDATE_ONLY,
    PILOT,
    PROBE_FILE,
    RecallProbe,
    same_freeze,
    score_offline,
)
from ripple_data.killtest.judged_runner import judged_inputs, run_judged
from ripple_data.killtest.judged_store import (
    JUDGED_FILE,
    SEALS_DIR,
    freeze_candidate,
    freeze_judged,
    load_judged,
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
        readings = true_readings([e for e in edges if e.src_id == hub])
        items.append((pack, judged_set(pack, readings, manifest=freeze.judge)))
    return seal_all(items, freeze)


def _run(inputs: ForwardInputs, tmp: Path, headers: tuple[str, str]) -> Json:
    return run_judged(tmp, lambda f: judged_inputs(inputs, f), headers[0], headers[1])


def _probe(tmp: Path, digest: str, contaminated: bool) -> None:
    probe = RecallProbe(
        kind="recall_probe",
        manifest_sha256=digest,
        probed=5,
        hits=3 if contaminated else 0,
        contaminated=contaminated,
        probed_at=datetime(2027, 1, 2, tzinfo=UTC),
    )
    (tmp / PROBE_FILE).write_text(probe.model_dump_json(), "utf-8")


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
    seen = json.loads((tmp_path / JUDGED_FILE).read_text("utf-8"))["seals_seen"]
    assert [e["seal_hash"] for e in seen] == [first.seal_hash, third.seal_hash]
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
    (tmp_path / SEALS_DIR / f"{days[2][2]}_{days[2][1]}.json").unlink()
    gone = _run(inputs, tmp_path, registered)
    assert "no longer on the valid seal chain" in str(gone["status"])
    assert str(days[1][2]) in str(gone["status"])
    assert json.loads((tmp_path / JUDGED_FILE).read_text("utf-8")) == stored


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
    with pytest.raises(DataError, match="recall probe"):
        score_offline(tmp_path, PILOT, judged, chosen)
    _probe(tmp_path, manifest_hash(candidate), contaminated=True)
    with pytest.raises(DataError, match="CONTAMINATED"):
        score_offline(tmp_path, PILOT, judged, chosen)
    _probe(tmp_path, "f" * 64, contaminated=False)
    with pytest.raises(DataError, match="another judge manifest"):
        score_offline(tmp_path, PILOT, judged, chosen)
    assert not (tmp_path / PILOT.file).exists()
    _probe(tmp_path, manifest_hash(_freeze(tmp_path)), contaminated=False)
    body = score_offline(tmp_path, PILOT, judged, chosen)
    assert body["heading"] == "Pilot (8 days, not a verdict, cannot support any claim)"
    assert at(body, "summary", "j_vs_b1", "verdict") == "INCONCLUSIVE"
    with pytest.raises(DataError, match="scored once"):
        score_offline(tmp_path, PILOT, judged, chosen)


def test_pilot_refuses_seals_from_a_candidate_with_another_judge(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = str(freeze_forward(inputs, tmp_path / FORWARD_FILE, True, 5)["header_sha256"])
    monkeypatch.setattr(judged_store, "FROZEN_HEADER", first)
    now = datetime(2027, 1, 1, tzinfo=UTC)
    freeze_candidate(tmp_path, FAKE_MANIFEST.model_copy(update={"samples": 9}), now)
    candidate = load_manifest(tmp_path / judged_store.CANDIDATE_FILE)
    assert candidate is not None
    chosen = sorted(inputs.past, key=lambda c: c[2])[-2:]
    write_seals(tmp_path / PILOT.seals_dir, _records(inputs, chosen, candidate, tmp_path))
    freeze_judged(tmp_path, FAKE_MANIFEST, now)
    final = _freeze(tmp_path)
    _probe(tmp_path, manifest_hash(final), contaminated=False)
    judged = judged_inputs(inputs, json.loads((tmp_path / FORWARD_FILE).read_text("utf-8")))
    with pytest.raises(DataError, match="no valid sealed judgement"):
        score_offline(tmp_path, PILOT, judged, chosen)
    assert same_freeze(final.model_copy(update={"registration": "x"}), final)
    assert not same_freeze(final.model_copy(update={"max_docs": 4}), final)


def test_registration_refusals_and_a_half_done_registration(
    inputs: ForwardInputs, tmp_path: Path, registered: tuple[str, str]
) -> None:
    freeze = _freeze(tmp_path)
    path = tmp_path / JUDGED_FILE
    store = json.loads(path.read_text("utf-8"))
    assert (
        run_judged(tmp_path, lambda f: judged_inputs(inputs, f), registered[0], None)["status"]
        == f"frozen; pin JUDGED_HEADER {registered[1]} before scoring"
    )
    with pytest.raises(DataError, match="registered once"):
        freeze_judged(tmp_path, FAKE_MANIFEST, datetime(2027, 1, 1, tzinfo=UTC))
    with pytest.raises(DataError, match="not the pinned"):
        load_judged(path, freeze, "0" * 64)
    other = freeze.model_copy(update={"seed": 1})
    with pytest.raises(DataError, match="another judge manifest"):
        load_judged(path, other, registered[1])
    for change, message in (
        ({"version": "7.4 v2.1"}, "is not a version"),
        ({"reads": {}}, "pinned v2.1 forward store"),
        ({"rules": {}}, "rules that differ"),
    ):
        path.write_text(json.dumps({**store, **change}), "utf-8")
        with pytest.raises(DataError, match=message):
            load_judged(path, freeze, None)
    path.write_text("{", "utf-8")
    with pytest.raises(DataError, match="not valid JSON"):
        load_judged(path, freeze, None)
    path.unlink()
    with pytest.raises(DataError, match="never recreated"):
        load_judged(path, freeze, registered[1])
    with pytest.raises(DataError, match="another judge"):
        freeze_judged(tmp_path, FAKE_MANIFEST.model_copy(update={"samples": 9}), datetime.now(UTC))
    freeze_judged(tmp_path, FAKE_MANIFEST, datetime(2027, 1, 1, tzinfo=UTC))
    assert _freeze(tmp_path) == freeze
    resumed = load_judged(path, freeze, None)
    assert resumed is not None
    assert resumed["registered_at"] == store["registered_at"]


def test_a_bad_judge_manifest_is_a_status_line(
    inputs: ForwardInputs, tmp_path: Path, registered: tuple[str, str]
) -> None:
    manifest = tmp_path / judged_store.MANIFEST_FILE
    misnamed = _freeze(tmp_path).model_copy(update={"registration": "7.4 J2"})
    manifest.write_text(misnamed.model_dump_json(), "utf-8")
    assert judged_line(_run(inputs, tmp_path, registered)).startswith("arm J: refused: ")
    manifest.write_text("{", "utf-8")
    assert "is not a judge freeze manifest" in judged_line(_run(inputs, tmp_path, registered))
