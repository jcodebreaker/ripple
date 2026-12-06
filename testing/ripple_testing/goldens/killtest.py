import hashlib
import json
from pathlib import Path

from ripple_contracts.models import Edge
from ripple_data.errors import DataError
from ripple_data.killtest.blocks import VARIANTS, GraphSource, Variant
from ripple_data.killtest.evaluate import loo_fits
from ripple_data.killtest.fitting import fit_all
from ripple_data.killtest.forward_store import (
    FORWARD_FILE,
    fit_from_json,
    fit_json,
    load_store,
    stored_rows,
)
from ripple_data.killtest.models import DayObs, Fit, FloatArray, Options
from ripple_data.killtest.scenario import predict
from ripple_data.killtest.table import param_table
from ripple_testing.goldens.core import Json, as_json, differences, render
from ripple_testing.goldens.killtest_report import development_report
from ripple_testing.goldens.world import World, copy_database, open_world

REGISTERED = Variant()
MAX_DETAIL = 25
INPUT_KEYS = ("/inputs", "/edges")
REPORT_KEY = "report"


def day_inputs(day: DayObs) -> Json:
    hub_day = day.hub_day
    return {
        "hub": hub_day.hub,
        "date": hub_day.day.isoformat(),
        "score": hub_day.score,
        "ar_hub": hub_day.ar_hub,
        "theta": hub_day.theta,
        "earnings": hub_day.earnings,
        "names": list(day.names),
        "y": day.y.tolist(),
        "beta_theme": day.beta_theme.tolist(),
        "theta_target": day.theta_target.tolist(),
        "asian": day.asian.tolist(),
        "hub_name": day.hub_name.tolist(),
    }


def day_key(day: DayObs) -> Json:
    return {"hub": day.hub_day.hub, "date": day.hub_day.day.isoformat()}


def arm_rows(found: list[tuple[DayObs, dict[str, FloatArray]]]) -> dict[str, Json]:
    arms = sorted({arm for _, predicted in found for arm in predicted})
    return {
        arm: [[day_key(day), list(day.names), predicted[arm].tolist()] for day, predicted in found]
        for arm in arms
    }


def predictions(
    days: list[DayObs], source: GraphSource, fits: list[Fit], options: Options
) -> dict[str, Json]:
    return arm_rows(
        [
            (day, predict(day, source.ids, source.edges(day.hub_day.day), param_table(f), options))
            for day, f in zip(days, fits, strict=True)
        ]
    )


def filtered(days: list[DayObs], variant: Variant) -> list[DayObs]:
    chooser = variant.names
    return days if chooser is None else [d.subset(chooser(d)) for d in days]


def development_arms(world: World, variant: Variant) -> dict[str, Json]:
    days = filtered(world.development_days, variant)
    graph = world.source.graph(variant.options.alpha)
    fits = loo_fits(days, graph, variant.options)
    return predictions(days, world.source, fits, variant.options)


def holdout_fit(world: World, variant: Variant) -> Fit:
    graph = world.source.graph(variant.options.alpha)
    return fit_all(filtered(world.development_days, variant), graph, variant.options)


def holdout_days(world: World, variant: Variant) -> list[DayObs]:
    days = filtered(world.holdout_days, variant)
    wanted = variant.days
    return days if wanted is None else [d for d in days if wanted(d)]


def holdout_arms(world: World, variant: Variant) -> dict[str, Json]:
    fit = holdout_fit(world, variant)
    days = holdout_days(world, variant)
    return predictions(days, world.source, [fit] * len(days), variant.options)


def edge_rows(edges: list[Edge]) -> Json:
    rows: Json = [e.model_dump(mode="json") for e in sorted(edges, key=lambda e: e.edge_id)]
    return rows


def edge_inputs(source: GraphSource, days: list[DayObs]) -> Json:
    as_of = source.as_of
    if as_of is None:
        return edge_rows(source.current)
    return [edge_rows(as_of(d.hub_day.day)) for d in days]


def development_dataset(world: World) -> Json:
    graph = world.source.graph(REGISTERED.options.alpha)
    fits = loo_fits(world.development_days, graph, REGISTERED.options)
    return {
        "inputs": [day_inputs(d) for d in world.development_days],
        "edges": edge_inputs(world.source, world.development_days),
        "fits": [as_json(fit_json(f)) for f in fits],
        "arms": development_arms(world, REGISTERED),
        "variants": {name: development_arms(world, v) for name, v in VARIANTS.items()},
    }


def holdout_dataset(world: World) -> Json:
    return {
        "inputs": [day_inputs(d) for d in world.holdout_days],
        "edges": edge_inputs(world.source, world.holdout_days),
        "fits": [as_json(fit_json(holdout_fit(world, REGISTERED)))],
        "arms": holdout_arms(world, REGISTERED),
        "variants": {name: holdout_arms(world, v) for name, v in VARIANTS.items()},
    }


def forward_days(world: World, report_dir: Path) -> tuple[list[DayObs], GraphSource, Fit]:
    store = load_store(report_dir / FORWARD_FILE)
    if store is None:
        raise DataError(f"{report_dir / FORWARD_FILE} is missing")
    fit = fit_from_json(store.get("fit"))
    scored = {str(r.get("date")) for r in stored_rows(store) if not r.get("thin")}
    chosen = [c for c in world.sets.forward if c[2].isoformat() in scored]
    days = [world.builder.observe(hub, day, score)[0] for score, hub, day in chosen]
    ids, kb = world.ids, world.kb
    source = GraphSource(ids, world.source.current, as_of=lambda d: kb.edges_between(ids, d))
    return days, source, fit


def forward_dataset(world: World, report_dir: Path) -> Json:
    days, source, fit = forward_days(world, report_dir)
    return {
        "inputs": [day_inputs(d) for d in days],
        "edges": edge_inputs(source, days),
        "fits": [as_json(fit_json(fit))],
        "arms": predictions(days, source, [fit] * len(days), REGISTERED.options),
        "variants": {},
    }


def _datasets(world: World, report_dir: Path) -> dict[str, Json]:
    return {
        "development": development_dataset(world),
        "holdout": holdout_dataset(world),
        "forward": forward_dataset(world, report_dir),
    }


def killtest_outputs(
    db_path: Path, seed_dir: Path, report_dir: Path, work: Path, report: bool = True
) -> Json:
    world = open_world(copy_database(db_path, work), seed_dir, report_dir)
    try:
        found = _datasets(world, report_dir)
        return {**found, REPORT_KEY: development_report(world, report_dir)} if report else found
    finally:
        world.kb.close()


def digest(value: Json) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sections(value: Json) -> Json:
    if not isinstance(value, dict):
        return digest(value)
    return {key: digest(part) for key, part in value.items()}


def digests(outputs: Json) -> Json:
    if not isinstance(outputs, dict):
        return digest(outputs)
    return {
        key: sections(value) if key == REPORT_KEY else digests(value)
        for key, value in outputs.items()
    }


def check_killtest(golden: Path, local: Path, outputs: Json, update: bool) -> list[str]:
    found = digests(outputs)
    if update:
        golden.write_text(render(found), "utf-8")
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text(json.dumps(outputs, sort_keys=True), "utf-8")
        return []
    expected: Json = json.loads(golden.read_text("utf-8"))
    problems = [f"sha256 changed at {p}" for p in differences(expected, found)]
    if any(p.split(":")[0].endswith(INPUT_KEYS) for p in problems):
        problems.append("the price or graph inputs changed: var/ripple.db is not the recorded one")
    if problems and local.is_file():
        recorded: Json = json.loads(local.read_text("utf-8"))
        problems += differences(recorded, json.loads(json.dumps(outputs)))[:MAX_DETAIL]
    return problems
