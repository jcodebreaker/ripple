from pathlib import Path

from ripple_data.errors import DataError
from ripple_data.killtest.blocks import GraphSource, development_block
from ripple_data.killtest.fitting import fit_all
from ripple_data.killtest.forward import forward_block
from ripple_data.killtest.forward_runner import ForwardInputs, frozen_from
from ripple_data.killtest.forward_store import FORWARD_FILE, load_store, stored_rows
from ripple_data.killtest.models import Options
from ripple_data.killtest.params import fitted_params
from ripple_data.killtest.placebo import PLACEBO_DRAWS, placebo_mappings
from ripple_data.killtest.report import block_json, rules_json
from ripple_data.killtest.runner import VERSION_1_FILE, check_development
from ripple_data.killtest.table import fitted_table
from ripple_testing.goldens.core import Json, as_json
from ripple_testing.goldens.world import World


def forward_inputs(world: World) -> ForwardInputs:
    ids, kb = world.ids, world.kb
    return ForwardInputs(
        builder=world.builder,
        ids=ids,
        hubs=world.hubs,
        past=world.sets.development + world.stored_holdout,
        forward=world.sets.forward,
        source=GraphSource(ids, world.source.current, as_of=lambda d: kb.edges_between(ids, d)),
    )


def forward_report(world: World, report_dir: Path) -> Json:
    store = load_store(report_dir / FORWARD_FILE)
    if store is None:
        raise DataError(f"{report_dir / FORWARD_FILE} is missing")
    frozen = frozen_from(store, forward_inputs(world))
    return {
        "block": as_json(forward_block(stored_rows(store), {})),
        "placebo_mappings": as_json(frozen.mappings),
    }


def development_report(world: World, report_dir: Path) -> Json:
    check_development(world.sets.development, report_dir / VERSION_1_FILE)
    mappings = placebo_mappings(world.ids, world.hubs, PLACEBO_DRAWS)
    block = development_block(world.development, world.source, mappings)
    fit = fit_all(world.development_days, world.source.graph(Options().alpha))
    params = fitted_params(fitted_table(fit))
    return {
        "rules": as_json(rules_json(world.sets.threshold)),
        "development_exploratory": as_json(block_json(block)),
        "fitted_parameters": [as_json(p.model_dump(mode="json")) for p in params],
        "forward": forward_report(world, report_dir),
    }
