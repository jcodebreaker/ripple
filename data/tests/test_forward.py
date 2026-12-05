import json
import threading
import time
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from ripple_contracts.models import Edge
from ripple_data.errors import DataError
from ripple_data.killtest import dataset, forward, forward_runner
from ripple_data.killtest.blocks import GraphSource
from ripple_data.killtest.forward import comparisons, forward_block
from ripple_data.killtest.forward_runner import (
    NOT_FROZEN,
    NOT_STARTED,
    ForwardInputs,
    freeze_forward,
    frozen_from,
    run_forward,
)
from ripple_data.killtest.forward_store import FORWARD_FILE, fit_from_json, fit_json
from ripple_data.killtest.placebo import placebo_mappings
from ripple_data.killtest.rendering import render_markdown
from ripple_data.testing_forward import HUBS, NAMES, SPLIT, forward_edges, forward_world, suppliers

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

    def as_of(day: date) -> list[Edge]:
        return edges

    source = GraphSource(ids, edges, as_of=as_of)
    return ForwardInputs(
        builder, ids, {"ha", "hb"}, sets.development + sets.holdout, sets.forward, source
    )


def _freeze(inputs: ForwardInputs, path: Path, draws: int = 20) -> str:
    return str(freeze_forward(inputs, path, True, draws)["header_sha256"])


def _run(inputs: ForwardInputs, path: Path, header: str) -> str:
    return json.dumps(run_forward(inputs, path, True, header))


def _refuse(*args: object) -> None:
    raise AssertionError("a stored forward day or the frozen fit was recomputed")


def test_forward_block_scores_new_days_once_and_reads_them_back(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / FORWARD_FILE
    header = _freeze(inputs, path)
    assert len(inputs.forward) >= 25
    cut = inputs.forward[9][2]
    real_ready = inputs.builder.ready
    monkeypatch.setattr(inputs.builder, "ready", lambda d: d <= cut and real_ready(d))
    first = json.loads(_run(inputs, path, header))
    stored = json.loads(path.read_text("utf-8"))["days"]
    assert [r["date"] for r in stored] == [c[2].isoformat() for c in inputs.forward[:10]]
    assert all(r["missing_names"] == [] for r in stored)
    assert first["checkpoints"] == {}
    assert first["candidates_not_scored_yet"] == len(inputs.forward) - 10
    assert {"running"} <= set(first["comparisons"]["M"])
    assert "verdict" not in str(first["comparisons"])
    monkeypatch.setattr(inputs.builder, "ready", real_ready)
    monkeypatch.setattr(forward_runner, "create_store", _refuse)
    second = json.loads(_run(inputs, path, header))
    again = json.loads(path.read_text("utf-8"))
    assert again["days"][:10] == stored
    assert len(again["days"]) == min(len(inputs.forward), 40)
    assert second["checkpoints"]["20"]["comparisons"]["M"]["verdict"]
    monkeypatch.setattr(forward_runner, "score_forward_day", _refuse)
    third = json.loads(_run(inputs, path, header))
    assert third["result"] == second["result"]
    assert third["comparisons"] == second["comparisons"]
    assert not list(tmp_path.glob("*.tmp"))


def test_checkpoints_use_the_first_scored_days_by_date(
    inputs: ForwardInputs, tmp_path: Path
) -> None:
    path = tmp_path / FORWARD_FILE
    header = _freeze(inputs, path, 5)
    late = replace(inputs, forward=inputs.forward[3:])
    json.loads(_run(late, path, header))
    block = json.loads(_run(inputs, path, header))
    rows = json.loads(path.read_text("utf-8"))["days"]
    dates = [r["date"] for r in rows]
    assert dates == sorted(dates)
    assert dates[:3] == [c[2].isoformat() for c in inputs.forward[:3]]
    assert len(rows) > 20
    first = json.loads(json.dumps(comparisons(rows[:20])))
    assert block["checkpoints"]["20"]["comparisons"] == first
    assert block["checkpoints"]["20"]["comparisons"] != json.loads(json.dumps(comparisons(rows)))
    shuffled = forward_block(rows[::-1], {})
    assert json.loads(json.dumps(shuffled["checkpoints"])) == block["checkpoints"]


def test_scoring_stops_after_the_final_forward_day(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / FORWARD_FILE
    header = _freeze(inputs, path, 5)
    monkeypatch.setattr(forward_runner, "FINAL_DAY", 6)
    block = json.loads(_run(inputs, path, header))
    assert len([r for r in json.loads(path.read_text("utf-8"))["days"] if not r.get("thin")]) == 6
    assert block["candidates_not_scored_yet"] == len(inputs.forward) - 6


def test_forward_rows_carry_frozen_parameters_placebos_and_ranges(
    inputs: ForwardInputs, tmp_path: Path
) -> None:
    path = tmp_path / FORWARD_FILE
    block = json.loads(_run(inputs, path, _freeze(inputs, path)))
    store = json.loads(path.read_text("utf-8"))
    frozen = store["fit"]
    assert store["placebo"] == {"draws": 20, "random_seed": 20261204, "matched_seed": 20261205}
    assert len(store["past_days"]) == len(inputs.past)
    row = json.loads(path.read_text("utf-8"))["days"][0]
    assert row["frozen"]["kappa"] == frozen["kappa"]
    assert len(row["placebo"]["random"]["B2"]) == 20
    assert len(row["placebo"]["matched"]["M"]) == 20
    assert set(row["range"]["names"]) <= {n.lower() for n in suppliers(row["hub"].upper())}
    assert row["range"]["names"]
    for model in ("B2", "M"):
        found = block["comparisons"][model]
        assert {"p_placebo", "p_matched", "placebo_mean_spearman", "matched_mean_spearman"} <= set(
            found
        )
    assert block["range_test"]["name_days"] == sum(
        len(r["range"]["names"]) for r in json.loads(path.read_text("utf-8"))["days"]
    )
    members = store["bands"]["members"]
    assert sorted(members) == sorted(n.lower() for n in NAMES)
    assert sorted(np.bincount(list(members.values()))) == [10, 10, 10]
    text = render_markdown({"forward": block, "holdout": None, "development_exploratory": {}})
    assert "p matched" in text
    assert "| Comparison | Running |" in text
    assert "Range test for direct suppliers" in text


def test_frozen_bands_and_placebo_streams(inputs: ForwardInputs, tmp_path: Path) -> None:
    path = tmp_path / FORWARD_FILE
    _freeze(inputs, path, 7)
    store = json.loads(path.read_text("utf-8"))
    builder = inputs.builder
    split = dataset.REGISTERED
    betas = store["bands"]["beta_theme"]
    assert store["bands"]["as_of"] == split.isoformat()
    for name, beta in betas.items():
        assert beta == pytest.approx(round(builder.beta_as_of(name, split), 6))
    assert any(abs(builder.first_beta(n) - b) > 1e-3 for n, b in betas.items())
    frozen = frozen_from(store, inputs)
    assert frozen.mappings["random"] == placebo_mappings(inputs.ids, inputs.hubs, 7)
    assert fit_json(fit_from_json(store["fit"])) == store["fit"]


def test_forward_is_frozen_only_by_the_explicit_command(
    inputs: ForwardInputs, tmp_path: Path
) -> None:
    path = tmp_path / FORWARD_FILE
    assert run_forward(inputs, path, False)["status"] == NOT_STARTED
    assert run_forward(inputs, path, True)["status"] == NOT_FROZEN
    assert not path.exists()
    assert "not frozen" in render_markdown({"forward": run_forward(inputs, path, True)})
    with pytest.raises(DataError, match="after the holdout"):
        freeze_forward(inputs, path, False, 5)
    header = _freeze(inputs, path, 5)
    with pytest.raises(DataError, match="frozen once"):
        freeze_forward(inputs, path, True, 5)
    with pytest.raises(DataError, match="not the pinned"):
        run_forward(inputs, path, True)
    store = json.loads(path.read_text("utf-8"))
    store["created_at"] = "2026-12-06T00:00:00+00:00"
    path.write_text(json.dumps(store), "utf-8")
    with pytest.raises(DataError, match="not the pinned"):
        run_forward(inputs, path, True, header)
    path.write_text("{", "utf-8")
    with pytest.raises(DataError, match="never rebuilt"):
        run_forward(inputs, path, True, header)
    path.write_text(json.dumps({"version": "old"}), "utf-8")
    with pytest.raises(DataError, match="forward store"):
        run_forward(inputs, path, True, header)


def test_concurrent_scorers_score_each_day_once(
    inputs: ForwardInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / FORWARD_FILE
    header = _freeze(inputs, path, 3)
    scored: list[str] = []
    real = forward.score_forward_day

    def slow(*args: object, **kwargs: object) -> Json:
        row = real(*args, **kwargs)  # type: ignore[arg-type]
        scored.append(str(row["date"]))
        time.sleep(0.002)
        return row

    monkeypatch.setattr(forward_runner, "score_forward_day", slow)
    start = threading.Barrier(4)
    errors: list[DataError] = []

    def score() -> None:
        start.wait()
        try:
            run_forward(inputs, path, True, header)
        except DataError as error:
            errors.append(error)

    threads = [threading.Thread(target=score) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(scored) == len(set(scored))
    assert sorted(scored) == [
        r["date"] for r in json.loads(path.read_text("utf-8"))["days"] if not r.get("thin")
    ]
