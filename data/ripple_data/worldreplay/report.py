import json
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import numpy as np

from ripple_contracts.world import (
    CHANNEL_UNIT,
    W_MAP_SHA256,
    AnalogueEvent,
    Catalogue,
    ChannelUnit,
    EventLibrary,
    Ring,
    WorldSpec,
    WorldTarget,
)
from ripple_data.world.files import write_atomic
from ripple_data.world.panel import WorldPanel, WorldPrices
from ripple_data.worldreplay.arms import (
    PERCENT,
    Baselines,
    Moves,
    baseline_bands,
    engine_bands,
    realised_moves,
)
from ripple_data.worldreplay.assembler import Assembler, chosen_spec
from ripple_data.worldreplay.freeze import Frozen
from ripple_data.worldreplay.inputs import InputBuilder, ReplayInputs, Skipped
from ripple_data.worldreplay.markdown import render_markdown
from ripple_data.worldreplay.metrics import (
    EventCase,
    Values,
    clean,
    comparisons,
    coverage_reading,
    event_values,
    means,
    not_worse,
)
from ripple_data.worldreplay.registration import (
    HONESTY,
    HORIZONS,
    KNOWN_BIAS,
    N_RUNS,
    PRIMARY_HORIZON,
    PRIMARY_READING,
    REGISTRATION,
    REGISTRATION_SHA256,
    REGISTRY_SHA256,
    REGISTRY_VERSION,
    ROLE,
    Arm,
    Reading,
)
from ripple_engine import ENGINE_VERSION, InvalidSpecError

type Json = dict[str, object]

REPORT_STEM = "world_replay_r1"


@dataclass(frozen=True)
class Scored:
    row: Json
    values: dict[str, Values]


@dataclass(frozen=True)
class Forecast:
    inputs: ReplayInputs
    spec: WorldSpec
    targets: list[WorldTarget]
    case: EventCase


@dataclass(frozen=True)
class ReportPaths:
    json: Path
    markdown: Path


def _yield_row(target: WorldTarget) -> bool:
    channel = target.row.yardstick_for
    return channel is not None and CHANNEL_UNIT[channel] is ChannelUnit.YIELD_CHANGE


def _first_line(error: Exception) -> str:
    text = str(error).strip().splitlines()
    return f"{type(error).__name__}: {text[0] if text else ''}"


def same_type(inputs: ReplayInputs) -> list[str]:
    return [
        e.event_id
        for e in inputs.library.events
        if e.event_type is inputs.left_out.event_type and e.event_id != inputs.exclude_event
    ]


def _case(
    inputs: ReplayInputs, panel: WorldPanel, targets: list[WorldTarget], outcome: Moves
) -> EventCase:
    base = Baselines(panel, inputs.catalogue, inputs.tables.records, same_type(inputs))
    arms = baseline_bands(targets, base)
    return EventCase(
        target_ids=tuple(t.target_id for t in targets),
        rings=tuple(t.row.ring for t in targets),
        ranked=np.array([not _yield_row(t) for t in targets], dtype=np.bool_),
        outcome={
            h: np.array([outcome[t.target_id][h] * PERCENT for t in targets]) for h in HORIZONS
        },
        arms=arms,
    )


class Replay:
    def __init__(
        self,
        prices: WorldPrices,
        catalogue: Catalogue,
        library: EventLibrary,
        as_of: date,
        assembler: Assembler,
    ) -> None:
        self.builder = InputBuilder(prices, catalogue, library, as_of)
        self.assembler = assembler
        self._outcomes: dict[str, Moves] = {}

    def outcomes(self, event: AnalogueEvent) -> Moves:
        if event.event_id not in self._outcomes:
            records = self.builder.today().records
            self._outcomes[event.event_id] = realised_moves(
                self.builder.full, self.builder.catalogue, records, event.event_id
            )
        return self._outcomes[event.event_id]

    def forecast(self, event: AnalogueEvent, reading: Reading) -> Forecast | Skipped:
        inputs = self.builder.build(event, reading)
        if isinstance(inputs, Skipped):
            return inputs
        try:
            specs = self.assembler(inputs)
        except InvalidSpecError as error:
            return Skipped(event.event_id, reading, f"assembler: {_first_line(error)}")
        spec = chosen_spec(specs, inputs)
        outcome = self.outcomes(event)
        targets = [t for t in spec.targets if t.target_id in outcome]
        if len(targets) < 2:
            return Skipped(event.event_id, reading, "fewer than two targets have a realised move")
        panel = WorldPanel(self.builder.prices, inputs.as_of)
        case = _case(inputs, panel, targets, outcome)
        engine = engine_bands(spec, targets, case.arms[Arm.W2])
        return Forecast(inputs, spec, targets, replace(case, arms={**case.arms, **engine}))

    def score(self, event: AnalogueEvent, reading: Reading) -> Scored | Skipped:
        found = self.forecast(event, reading)
        if isinstance(found, Skipped):
            return found
        targets = found.targets
        values = event_values(found.case)
        row: Json = {
            "event_id": event.event_id,
            "event_type": event.event_type.value,
            "first_session": event.first_session.isoformat(),
            "analogues": len(found.spec.analogues),
            "same_type_events": len(same_type(found.inputs)),
            "targets": len(targets),
            "ring0": sum(1 for t in targets if t.row.ring is Ring.MARKET),
            "ring1": sum(1 for t in targets if t.row.ring is Ring.GROUPS),
            "metrics": {
                arm: {key: clean(v) for key, v in sorted(arm_values.items())}
                for arm, arm_values in sorted(values.items())
            },
        }
        return Scored(row=row, values=values)

    def reading(self, reading: Reading) -> Json:
        rows: list[Json] = []
        values: list[dict[str, Values]] = []
        skipped: list[Json] = []
        for event in self.builder.library.events:
            found = self.score(event, reading)
            if isinstance(found, Skipped):
                skipped.append({"event_id": found.event_id, "reason": found.reason})
                continue
            rows.append(found.row)
            values.append(found.values)
        body: Json = {
            "events": rows,
            "skipped": skipped,
            "means": means(values),
            "comparisons": comparisons(values),
            "used_for_statements": reading is PRIMARY_READING,
        }
        if reading is PRIMARY_READING:
            body["not_worse"] = not_worse(values)
            body["coverage"] = coverage_reading(values)
        return body


def run_replay(
    prices: WorldPrices,
    catalogue: Catalogue,
    library: EventLibrary,
    as_of: date,
    assembler: Assembler,
    frozen: Frozen,
) -> Json:
    replay = Replay(prices, catalogue, library, as_of, assembler)
    return {
        "registration": REGISTRATION,
        "registration_sha256": REGISTRATION_SHA256,
        "registered_at": frozen.registered_at,
        "as_of": as_of.isoformat(),
        "library_version": frozen.library_version,
        "library_sha256": frozen.library_sha256,
        "catalogue_version": frozen.catalogue_version,
        "catalogue_sha256": frozen.catalogue_sha256,
        "registry_version": REGISTRY_VERSION,
        "registry_sha256": REGISTRY_SHA256,
        "wmap_sha256": W_MAP_SHA256,
        "engine_version": ENGINE_VERSION,
        "n_runs": N_RUNS,
        "primary": {"reading": PRIMARY_READING.value, "horizon": PRIMARY_HORIZON.value},
        "readings": {r.value: replay.reading(r) for r in Reading},
        "role": ROLE,
        "honesty": HONESTY,
        "known_bias": KNOWN_BIAS,
    }


def report_text(report: Json) -> str:
    return json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def write_report(report: Json, out_dir: Path) -> ReportPaths:
    stem = f"{REPORT_STEM}_{report['as_of']}"
    paths = ReportPaths(json=out_dir / f"{stem}.json", markdown=out_dir / f"{stem}.md")
    write_atomic(paths.json, report_text(report))
    write_atomic(paths.markdown, render_markdown(report))
    return paths
