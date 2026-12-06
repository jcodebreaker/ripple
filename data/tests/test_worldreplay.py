import ast
import copy
import json
import math
import tomllib
from dataclasses import replace
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from ripple_contracts.models import Bar, ImpliedVol
from ripple_contracts.world import (
    W_MAP_SHA256,
    W_MAP_VERSION,
    AnalogueEvent,
    Channel,
    ChannelDirection,
    ChannelStrength,
    Horizon,
    Ring,
    SelectionKept,
    SelectionReason,
    SelectionReport,
    WorldSpec,
    WorldTarget,
    feature_mismatches,
    match_weight,
    neutral_judgement,
    record_weight,
    with_world_hash,
)
from ripple_data import cli
from ripple_data.errors import DataError
from ripple_data.world import MappingPrices
from ripple_data.world.moves import WINDOW
from ripple_data.world.panel import WorldPanel
from ripple_data.world.prices import load_world_prices, open_world_store, world_symbols
from ripple_data.world.records import MARKET_ID, entity_record
from ripple_data.worldreplay import (
    REGISTRATION_FILE,
    REGISTRATION_SHA256,
    Arm,
    LeakError,
    Reading,
    Replay,
    ReplayInputs,
    drift,
    file_sha1,
    load_frozen_report,
    load_registration,
    registration_rules,
    registration_sha256,
)
from ripple_data.worldreplay import cli as replay_cli
from ripple_data.worldreplay.arms import Bands, realised_moves
from ripple_data.worldreplay.assembler import Assembler
from ripple_data.worldreplay.inputs import replay_event
from ripple_data.worldreplay.metrics import EventCase, event_values, not_worse
from ripple_data.worldreplay.report import Forecast, same_type
from ripple_engine import SHIPPED_WORLD_REGISTRY, NoAnalogueError
from ripple_testing.world_fakes import FAKE_AS_OF, fake_catalogue, fake_library
from ripple_testing.world_fixture import FIXTURE_CREATED_AT, FIXTURE_RUN_ID, KEPT_IDS, fixture_panel
from ripple_testing.world_prices import LEVEL_SYMBOLS

REPO = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 7, tzinfo=UTC)
SENTINEL = "ember_ridge_war_2019_03"
LATER = "falcon_pier_strike_2019_07"
FLIPPED = {"direction": ChannelDirection.OPPOSITE, "strength": ChannelStrength.MUCH_STRONGER}


def assemble(
    inputs: ReplayInputs, honour_exclusion: bool = True, flip: bool = False
) -> list[WorldSpec]:
    registry = SHIPPED_WORLD_REGISTRY
    rule = registry.record_rule
    event, tables, catalogue = inputs.event, inputs.tables, inputs.catalogue
    version = event.versions[0]
    keep = inputs.exclude_event if honour_exclusion else None
    analogues = [a for a in inputs.library.events if a.event_id != keep]
    if not analogues:
        raise NoAnalogueError("no analogue is left")
    matches = {
        a.event_id: match_weight(
            feature_mismatches(event.event_type, version.features, a.event_type, a.features),
            rule.gamma,
        )
        for a in analogues
    }
    sensitivities = {s.target_id: s for s in tables.sensitivities}
    records = {
        r.target_id: r.model_copy(update={"entries": [e for e in r.entries if e.event_id != keep]})
        for r in tables.records
    }
    targets = [
        WorldTarget(
            row=catalogue.row(t),
            sensitivity=sensitivities[t],
            record=records[t],
            record_weight=record_weight([matches[e.event_id] for e in records[t].entries], rule),
        )
        for t in KEPT_IDS
        if t in sensitivities and t in records
    ]
    reach = registry.default_reach(event.event_type)
    kept = [
        SelectionKept(
            target_id=t.target_id,
            reason=SelectionReason.SCORE,
            score=0.0,
            channel_score=0.0,
            record_score=0.0,
            record_weight=t.record_weight,
        )
        for t in targets
    ]
    spec = WorldSpec(
        spec_id=f"{FIXTURE_RUN_ID}:{inputs.left_out.event_id}",
        spec_version=1,
        run_id=FIXTURE_RUN_ID,
        event=event,
        version=version,
        analogues=analogues,
        channel_moves=[m for m in tables.channel_moves if m.event_id != keep],
        channel_priors=tables.preferred_priors(),
        judgements=[
            neutral_judgement(version.version_id, c, reach[c]).model_copy(
                update=FLIPPED if flip else {}
            )
            for c in sorted(Channel, key=lambda c: c.value)
        ],
        targets=targets,
        record_rule=rule,
        catalogue_version=catalogue.catalogue_version,
        library_version=inputs.library.library_version,
        wmap_version=W_MAP_VERSION,
        wmap_sha256=W_MAP_SHA256,
        registry_version=registry.registry_version,
        registry_sha256=registry.sha256,
        selection=SelectionReport(
            considered=len(catalogue.rows), budget_groups=10, budget_stocks=15, kept=kept
        ),
        pipeline_version="worldreplay-fake-1",
        created_at=FIXTURE_CREATED_AT,
        input_hash="",
    )
    return [with_world_hash(spec)]


def fake_assembler(inputs: ReplayInputs) -> list[WorldSpec]:
    return assemble(inputs)


def _prices(sentinel: AnalogueEvent | None = None) -> MappingPrices:
    panel = fixture_panel()
    closes = {}
    for i, (symbol, values) in enumerate(sorted(panel.closes.items())):
        bumped = values.copy()
        if sentinel is not None:
            at = panel.position(sentinel.first_session)
            steps = 0.002 * (i + 1) * np.arange(1, WINDOW + 1)
            inside = slice(at, at + WINDOW)
            if symbol in LEVEL_SYMBOLS:
                bumped[inside] += steps
            else:
                bumped[inside] *= np.exp(steps)
        closes[symbol] = bumped
    return MappingPrices.from_arrays(panel.sessions, closes)


def _dict(body: object, key: str) -> dict[str, object]:
    assert isinstance(body, dict)
    found = body[key]
    assert isinstance(found, dict)
    return found


def _list(body: dict[str, object], key: str) -> list[object]:
    found = body[key]
    assert isinstance(found, list)
    return found


def _event(event_id: str) -> AnalogueEvent:
    return next(e for e in fake_library().events if e.event_id == event_id)


def _forecast(replay: Replay, event: AnalogueEvent, reading: Reading) -> Forecast:
    found = replay.forecast(event, reading)
    assert isinstance(found, Forecast)
    return found


def test_the_registration_text_is_pinned() -> None:
    rules = registration_rules()
    assert registration_sha256() == REGISTRATION_SHA256
    assert rules["scored_arms"] == ["W0", "W1", "W2", "W-channel", "W-record", "W"]
    assert rules["forward_only_arms"] == ["WJ"]
    worse = _dict(rules, "not_worse")
    assert (worse["arm"], worse["against"], worse["metric"]) == ("W", "W2", "spearman h5")
    assert (worse["margin"], worse["probability"], worse["min_events"]) == (0.05, 0.90, 10)
    assert _dict(rules, "coverage")["range"] == [0.70, 0.90]
    assert rules["bootstrap"] == {"unit": "event", "draws": 10_000, "seed": 20261206}
    frozen = _dict(rules, "frozen_inputs")
    registry = SHIPPED_WORLD_REGISTRY
    assert frozen["registry_sha256"] == registry.sha256
    assert frozen["record_rule"] == registry.record_rule.model_dump()


@pytest.mark.parametrize("assembler", [fake_assembler, replay_cli.assemble_replay])
def test_the_left_out_event_never_reaches_its_own_estimate(assembler: Assembler) -> None:
    catalogue, library = fake_catalogue(), fake_library()
    k, later = _event(SENTINEL), _event(LATER)
    clean = Replay(_prices(), catalogue, library, FAKE_AS_OF, assembler)
    planted = Replay(_prices(k), catalogue, library, FAKE_AS_OF, assembler)
    main = Reading.STRICTLY_BEFORE
    a, b = _forecast(clean, k, main), _forecast(planted, k, main)
    assert a.inputs.tables == b.inputs.tables
    assert a.spec == b.spec
    for arm in Arm:
        for h in (Horizon.H1, Horizon.H5):
            for part in ("point", "low", "high"):
                left = getattr(a.case.arms[arm][h], part)
                right = getattr(b.case.arms[arm][h], part)
                np.testing.assert_array_equal(left, right)
    assert not np.array_equal(a.case.outcome[Horizon.H1], b.case.outcome[Horizon.H1])
    assert _forecast(clean, later, main).spec != _forecast(planted, later, main).spec
    companion = _forecast(clean, k, Reading.ALL_BUT_ONE).inputs
    assert SENTINEL in [e.event_id for e in companion.library.events]
    assert SENTINEL not in same_type(companion)


def test_main_reading_cheats_raise_instead_of_skipping() -> None:
    catalogue, library = fake_catalogue(), fake_library()
    k, main = _event(SENTINEL), Reading.STRICTLY_BEFORE
    judged = Replay(_prices(), catalogue, library, FAKE_AS_OF, partial(assemble, flip=True))
    with pytest.raises(LeakError, match="judgements are not the registry's neutral"):
        judged.forecast(k, main)
    today = judged.builder.today()

    def peeking(inputs: ReplayInputs, stamped: bool) -> list[WorldSpec]:
        event = replay_event(k, FAKE_AS_OF) if stamped else inputs.event
        wide = replace(inputs, tables=today, library=library, exclude_event=k.event_id, event=event)
        return assemble(wide)

    stamped = Replay(_prices(), catalogue, library, FAKE_AS_OF, partial(peeking, stamped=True))
    with pytest.raises(LeakError, match="data ending on or after"):
        stamped.forecast(k, main)
    raw = Replay(_prices(), catalogue, library, FAKE_AS_OF, partial(peeking, stamped=False))
    with pytest.raises(ValidationError):
        raw.forecast(k, main)


def test_a_foreign_outcome_is_the_raw_local_move() -> None:
    panel = fixture_panel()
    us = pd.DatetimeIndex([pd.Timestamp(d) for d in panel.sessions])
    local = us[np.arange(len(us)) % 7 != 3] + pd.Timedelta(days=1)
    walk = np.exp(np.cumsum(0.01 * np.sin(np.arange(len(local)))))
    prices = MappingPrices(
        {
            "^GSPC": pd.Series(panel.closes["^GSPC"], index=us, dtype="float64"),
            "ZZJP.T": pd.Series(100.0 * walk, index=local, dtype="float64"),
        }
    )
    world = WorldPanel(prices, FAKE_AS_OF)
    base = fake_catalogue()
    row = base.row("stk_aegis_systems").model_copy(update={"symbol": "ZZJP.T"})
    catalogue = base.model_copy(update={"rows": [base.row(MARKET_ID), row]})
    library = fake_library()
    records = [entity_record(world, r, library) for r in catalogue.rows]
    event = library.events[2].event_id
    found = realised_moves(world, catalogue, records, event)[row.target_id]
    entry = next(e for e in records[1].entries if e.event_id == event)
    closes = prices.closes("ZZJP.T")
    assert closes is not None
    end = closes.index.get_loc(pd.Timestamp(entry.end_session))
    assert isinstance(end, int)
    for h, n in ((Horizon.H1, 1), (Horizon.H5, 5), (Horizon.H20, 20)):
        start = end - WINDOW + 1
        own = math.log(closes.iloc[start + n - 1] / closes.iloc[start - 1])
        assert found[h] == pytest.approx(own, abs=1e-12)
    market = next(e for e in records[0].entries if e.event_id == event)
    assert found[Horizon.H5] != pytest.approx(entry.move.h5 + market.move.h5, abs=1e-9)


def test_an_assembler_that_reads_the_left_out_event_is_refused() -> None:
    catalogue, library = fake_catalogue(), fake_library()
    leaky = partial(assemble, honour_exclusion=False)
    replay = Replay(_prices(), catalogue, library, FAKE_AS_OF, leaky)
    assert isinstance(_forecast(replay, _event(SENTINEL), Reading.STRICTLY_BEFORE), Forecast)
    with pytest.raises(LeakError, match="ember_ridge_war_2019_03 is an analogue of its own"):
        replay.forecast(_event(SENTINEL), Reading.ALL_BUT_ONE)


def _bands(point: list[float], half: float) -> Bands:
    p = np.array(point)
    return Bands(point=p, low=p - half, high=p + half)


def test_metrics_match_hand_computed_values() -> None:
    w = _bands([2.0, -1.0, -0.5, 9.0], 1.0)
    w0 = _bands([0.0, 0.0, 0.0, 0.0], 1.0)
    y = np.array([1.0, -2.0, 3.0, 0.5])
    case = EventCase(
        target_ids=("a", "b", "c", "rates"),
        rings=(Ring.MARKET, Ring.GROUPS, Ring.GROUPS, Ring.GROUPS),
        ranked=np.array([True, True, True, False]),
        outcome={Horizon.H1: y, Horizon.H5: y},
        arms={arm: {Horizon.H1: w0 if arm is Arm.W0 else w, Horizon.H5: w} for arm in Arm},
    )
    values = event_values(case)
    ours, none = values["W"], values["W0"]
    assert ours["spearman_h5"] == pytest.approx(0.5)
    assert ours["direction_ring0_h5"] == 1.0
    assert ours["direction_ring1_h5"] == pytest.approx(2 / 3)
    assert ours["coverage_h5"] == 0.5
    assert ours["interval_h5"] == pytest.approx(31 / 3)
    assert none["spearman_h1"] == 0.0
    assert none["direction_ring0_h1"] == 0.0
    assert none["coverage_h1"] == 0.5
    assert none["interval_h1"] == pytest.approx(12.0)
    assert ours["interval_skill_h1"] == pytest.approx(1 - (31 / 3) / 12)
    assert none["interval_skill_h1"] == 0.0
    single = event_values(replace(case, ranked=np.array([True, False, False, False])))
    assert single["W"]["spearman_h5"] is None
    assert single["W"]["coverage_h5"] == 0.5


def _rows(gains: list[float | None]) -> list[dict[str, dict[str, float | None]]]:
    return [{"W": {"spearman_h5": g}, "W2": {"spearman_h5": 0.0}} for g in gains]


def test_the_bootstrap_is_deterministic_and_applies_the_margin() -> None:
    varied = _rows([0.3, -0.2, 0.1, -0.4, 0.05, 0.2, -0.1, 0.0, 0.15, -0.3, 0.25])
    first, again = not_worse(varied), not_worse(copy.deepcopy(varied))
    assert first == again
    assert 0.0 < float(str(first["p_not_worse"])) < 1.0
    assert not_worse(_rows([-0.04] * 10))["status"] == "met"
    assert not_worse(_rows([-0.06] * 10))["status"] == "not_met"
    assert not_worse(_rows([0.5] * 9))["status"] == "too_few_events"
    unranked = not_worse(_rows([-0.04] * 9 + [None]))
    assert (unranked["events"], unranked["status"]) == (9, "too_few_events")


def test_no_product_package_may_import_the_gauge() -> None:
    config = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))
    contracts = config["tool"]["importlinter"]["contracts"]
    rule = next(c for c in contracts if c["id"] == "world-replay-internal")
    assert rule["type"] == "forbidden"
    assert set(rule["source_modules"]) == {"ripple_app", "ripple_engine", "ripple_research"}
    assert rule["forbidden_modules"] == ["ripple_data.worldreplay"]
    assert not rule.get("allow_indirect_imports", False)
    for package in ("app/ripple_app", "engine/ripple_engine", "research/ripple_research"):
        for path in (REPO / package).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text("utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
                if isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                assert not any(n.startswith("ripple_data.worldreplay") for n in names), path


class PanelSource:
    name = "synthetic"

    def daily_bars(self, symbols: list[str], start: date, end: date) -> list[Bar]:
        panel = fixture_panel()
        return [
            Bar(symbol=s, day=d, close=float(c), adj_close=float(c), volume=0.0)
            for s in symbols
            if s in panel.closes
            for d, c in zip(panel.sessions, panel.closes[s], strict=True)
            if start <= d <= end
        ]

    def implied_vol(self, symbol: str, as_of: date) -> ImpliedVol:
        raise NotImplementedError

    def market_cap_usd(self, symbol: str) -> float | None:
        return None


def test_the_freeze_waits_for_the_owner_and_comes_before_any_score(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(replay_cli, "load_catalogue", fake_catalogue)
    monkeypatch.setattr(replay_cli, "load_library", fake_library)
    monkeypatch.setattr(replay_cli, "default_assembler", lambda: fake_assembler)
    reports, world = tmp_path / "reports", tmp_path / "world"
    reports.mkdir()
    runner = CliRunner()
    freeze = ["world-replay-freeze", "--report-dir", str(reports)]
    refused = runner.invoke(cli.app, freeze)
    assert refused.exit_code == 1
    assert "owner's explicit go-ahead" in refused.output
    assert list(reports.iterdir()) == []
    run = ["world-replay", "--as-of", FAKE_AS_OF.isoformat(), "--world-dir", str(world)]
    unfrozen = runner.invoke(
        cli.app, [*run, "--out", str(tmp_path / "x"), "--registration", str(reports / "r.json")]
    )
    assert unfrozen.exit_code == 1
    assert "frozen before any score" in unfrozen.output
    assert not (tmp_path / "x").exists()
    done = runner.invoke(cli.app, [*freeze, "--i-have-owner-approval"])
    assert done.exit_code == 0, done.output
    path = reports / REGISTRATION_FILE
    assert load_registration(path, fake_catalogue(), fake_library()).registered_at
    again = runner.invoke(cli.app, [*freeze, "--i-have-owner-approval"])
    assert again.exit_code == 1
    assert "never recreated" in again.output
    assert file_sha1(path) == file_sha1(reports / REGISTRATION_FILE)


def _same_type_counts(reading: dict[str, object]) -> dict[str, object]:
    rows = [_dict({"r": x}, "r") for x in _list(reading, "events")]
    return {str(r["event_id"]): r["same_type_events"] for r in rows}


def _check_clean_failures(
    runner: CliRunner, base: list[str], report: dict[str, object], tmp_path: Path
) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{", "utf-8")
    unreadable = [*base, "--out", str(tmp_path / "c"), "--against", str(broken)]
    failed = runner.invoke(cli.app, [*unreadable, "--against-sha1", file_sha1(broken)])
    assert failed.exit_code == 1
    assert "is not readable JSON" in failed.output
    assert isinstance(failed.exception, SystemExit)
    other = tmp_path / "other.json"
    other.write_text(json.dumps({**report, "registration_sha256": "0" * 64}), "utf-8")
    foreign = [*base, "--out", str(tmp_path / "d"), "--against", str(other)]
    failed = runner.invoke(cli.app, [*foreign, "--against-sha1", file_sha1(other)])
    assert failed.exit_code == 1
    assert "different registrations" in failed.output
    assert isinstance(failed.exception, SystemExit)
    assert not (tmp_path / "c").exists()
    assert not (tmp_path / "d").exists()


def test_a_tiny_replay_is_complete_and_byte_identical_on_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(replay_cli, "load_catalogue", fake_catalogue)
    monkeypatch.setattr(replay_cli, "load_library", fake_library)
    monkeypatch.setattr(replay_cli, "default_assembler", lambda: fake_assembler)
    reports, world = tmp_path / "reports", tmp_path / "world"
    store = open_world_store(world)
    load_world_prices(store, PanelSource(), world_symbols(fake_catalogue()), FAKE_AS_OF, now=NOW)
    store.close()
    runner = CliRunner()
    frozen = runner.invoke(
        cli.app, ["world-replay-freeze", "--report-dir", str(reports), "--i-have-owner-approval"]
    )
    assert frozen.exit_code == 0, frozen.output
    base = ["world-replay", "--as-of", FAKE_AS_OF.isoformat(), "--world-dir", str(world)]
    base += ["--registration", str(reports / REGISTRATION_FILE)]
    first = runner.invoke(cli.app, [*base, "--out", str(tmp_path / "a")])
    assert first.exit_code == 0, first.output
    stem = f"world_replay_r1_{FAKE_AS_OF.isoformat()}"
    pinned = file_sha1(tmp_path / "a" / f"{stem}.json")
    rerun = [*base, "--out", str(tmp_path / "b"), "--against", str(tmp_path / "a" / f"{stem}.json")]
    second = runner.invoke(cli.app, [*rerun, "--against-sha1", pinned])
    assert second.exit_code == 0, second.output
    assert "drift: stable" in second.output
    for suffix in (".json", ".md"):
        a, b = (tmp_path / d / f"{stem}{suffix}" for d in ("a", "b"))
        assert a.read_bytes() == b.read_bytes()
    assert sorted(p.name for p in (tmp_path / "a").iterdir()) == [f"{stem}.json", f"{stem}.md"]
    assert sorted(p.name for p in reports.iterdir()) == [
        REGISTRATION_FILE,
        f"{REGISTRATION_FILE}.lock",
    ]
    report = load_frozen_report(tmp_path / "a" / f"{stem}.json", pinned)
    main = _dict(_dict(report, "readings"), "strictly_before")
    companion = _dict(_dict(report, "readings"), "all_but_one")
    assert [_dict({"r": r}, "r")["event_id"] for r in _list(companion, "events")] == [
        e.event_id for e in fake_library().events
    ]
    assert main["skipped"] == [
        {"event_id": "amber_gate_clash_2018_07", "reason": "no earlier event has a complete window"}
    ]
    assert sorted(_dict(main, "means")) == sorted(a.value for a in Arm)
    assert _dict(main, "not_worse")["status"] == "too_few_events"
    assert (main["used_for_statements"], companion["used_for_statements"]) == (True, False)
    assert "not_worse" not in companion
    moved = copy.deepcopy(report)
    means = _dict(_dict(_dict(moved, "readings"), "strictly_before"), "means")
    ours, sector = _dict(means, "W"), _dict(means, "W2")
    rank, cover = ours["spearman_h5"], sector["coverage_h5"]
    assert isinstance(rank, float)
    assert isinstance(cover, float)
    ours["spearman_h5"], sector["coverage_h5"] = rank + 0.2, cover + 0.01
    found = drift(report, moved)
    assert found["status"] == "moved"
    flagged = [_dict({"m": m}, "m") for m in _list(found, "moved")]
    assert [(m["arm"], m["metric"]) for m in flagged] == [("W", "spearman_h5")]
    with pytest.raises(DataError, match="not the pinned"):
        load_frozen_report(tmp_path / "a" / f"{stem}.json", "0" * 40)
    assert _same_type_counts(main)[SENTINEL] == 2
    assert _same_type_counts(companion)[SENTINEL] == 3
    _check_clean_failures(runner, base, report, tmp_path)
