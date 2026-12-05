import hashlib
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path

from ripple_contracts.models import Edge
from ripple_data.errors import DataError
from ripple_data.killtest.blocks import VARIANTS, GraphSource, Variant
from ripple_data.killtest.evaluate import loo_fits
from ripple_data.killtest.models import DayObs, Fit, Options
from ripple_data.killtest.scenario import predict
from ripple_data.killtest.table import param_table
from ripple_testing.goldens.core import Json, differences, render
from ripple_testing.goldens.killtest import (
    REGISTERED,
    arm_rows,
    digests,
    filtered,
    forward_days,
    holdout_days,
    holdout_fit,
)
from ripple_testing.goldens.world import World, copy_database, open_world

DATASETS = ("development", "holdout", "forward")
SECTIONS = ("arms", "variants")

type EdgesOf = Callable[[DayObs], list[Edge]]


def edges_by_day(source: GraphSource) -> EdgesOf:
    found: dict[date, list[Edge]] = {}

    def edges(day: DayObs) -> list[Edge]:
        moment = day.hub_day.day
        if moment not in found:
            found[moment] = source.edges(moment)
        return found[moment]

    return edges


def core_predictions(
    days: list[DayObs], edges: EdgesOf, fits: list[Fit], options: Options, ids: list[str]
) -> dict[str, Json]:
    return arm_rows(
        [
            (day, predict(day, ids, edges(day), param_table(fit), options))
            for day, fit in zip(days, fits, strict=True)
        ]
    )


def development_core(world: World, variant: Variant) -> dict[str, Json]:
    days = filtered(world.development_days, variant)
    fits = loo_fits(days, world.source.graph(variant.options.alpha), variant.options)
    edges = world.source.edges()
    return core_predictions(days, lambda _: edges, fits, variant.options, world.ids)


def holdout_core(world: World, variant: Variant, edges: EdgesOf) -> dict[str, Json]:
    days = holdout_days(world, variant)
    fits = [holdout_fit(world, variant)] * len(days)
    return core_predictions(days, edges, fits, variant.options, world.ids)


def _dataset(arms: Callable[[Variant], dict[str, Json]]) -> Json:
    return {
        "arms": arms(REGISTERED),
        "variants": {name: arms(variant) for name, variant in VARIANTS.items()},
    }


def forward_core(world: World, report_dir: Path) -> Json:
    days, source, fit = forward_days(world, report_dir)
    fits = [fit] * len(days)
    arms = core_predictions(days, edges_by_day(source), fits, REGISTERED.options, world.ids)
    return {"arms": arms, "variants": {}}


def core_outputs(db_path: Path, seed_dir: Path, report_dir: Path, work: Path) -> Json:
    world = open_world(copy_database(db_path, work), seed_dir, report_dir)
    try:
        edges = edges_by_day(world.source)
        return {
            "development": _dataset(lambda v: development_core(world, v)),
            "holdout": _dataset(lambda v: holdout_core(world, v, edges)),
            "forward": forward_core(world, report_dir),
        }
    finally:
        world.kb.close()


def prediction_sections(outputs: Json) -> Json:
    if not isinstance(outputs, dict):
        return None
    found: dict[str, Json] = {}
    for dataset in DATASETS:
        part = outputs.get(dataset)
        found[dataset] = {k: part.get(k) for k in SECTIONS} if isinstance(part, dict) else None
    return found


def recording_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def freeze_recording(recording: Path, golden: Path, target: Path, record: Path) -> str:
    if target.exists():
        raise DataError(f"{target} exists: the pre-switch recording is frozen once")
    sections = prediction_sections(json.loads(recording.read_text("utf-8")))
    pinned = prediction_sections(json.loads(golden.read_text("utf-8")))
    if differences(pinned, digests(sections)):
        raise DataError(f"{recording} does not match the digests in {golden}")
    text = render(sections)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, "utf-8")
    found = recording_digest(text)
    record.write_text(render({"sha256": found}), "utf-8")
    return found
