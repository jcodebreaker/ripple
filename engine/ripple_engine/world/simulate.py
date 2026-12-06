from collections.abc import Sequence

from pydantic import ValidationError

from ripple_contracts.enums import Stage
from ripple_contracts.world import WorldSpec, with_world_hash, world_seed, world_spec_hash
from ripple_engine.errors import InvalidSpecError
from ripple_engine.kernels.factor import FactorOutcome, RecordPath, simulate_factor
from ripple_engine.params.draws import Streams
from ripple_engine.version import ENGINE_VERSION
from ripple_engine.world.compile import CHANNELS, WorldPlan, compile_world
from ripple_engine.world.registry import SHIPPED_WORLD_REGISTRY, WorldRegistry
from ripple_engine.world.result import (
    WorldChannelBands,
    WorldResult,
    WorldTargetBands,
    WorldVersionResult,
    across_versions,
    band_unit,
    finite,
    world_moves,
)


def verify_world(spec: WorldSpec, registry: WorldRegistry) -> WorldSpec:
    try:
        WorldSpec.model_validate(spec.model_dump())
    except ValidationError as error:
        raise InvalidSpecError(f"the world spec is not valid: {error}") from error
    if spec.input_hash != world_spec_hash(spec):
        raise InvalidSpecError("the world spec's hash does not match its contents")
    same = (spec.registry_version, spec.registry_sha256) == (
        registry.registry_version,
        registry.sha256,
    )
    if not same or spec.record_rule != registry.record_rule:
        raise InvalidSpecError("the world spec was not built with this world registry")
    return spec


def with_world_registry(spec: WorldSpec, registry: WorldRegistry) -> WorldSpec:
    if spec.record_rule != registry.record_rule:
        raise InvalidSpecError("the spec's record rule is not the registry's")
    update = {"registry_version": registry.registry_version, "registry_sha256": registry.sha256}
    return with_world_hash(spec.model_copy(update=update))


def _outcome(
    spec: WorldSpec, registry: WorldRegistry, seed: int, n_runs: int, path: RecordPath
) -> tuple[WorldPlan, FactorOutcome]:
    if n_runs < 1:
        raise InvalidSpecError("a simulation needs at least one run")
    plan = compile_world(verify_world(spec, registry), registry.prior_events)
    outcome = simulate_factor(plan.model, Streams(seed), n_runs, path)
    if not (finite(outcome.targets) and finite(outcome.channels)):
        raise InvalidSpecError("the world simulation produced a value that is not finite")
    return plan, outcome


def replay_world(
    spec: WorldSpec,
    seed: int,
    n_runs: int,
    stage: Stage = Stage.FINAL,
    registry: WorldRegistry = SHIPPED_WORLD_REGISTRY,
    path: RecordPath = "mix",
) -> WorldVersionResult:
    plan, outcome = _outcome(spec, registry, seed, n_runs, path)
    targets = world_moves(outcome.targets)
    channels = world_moves(outcome.channels)
    return WorldVersionResult(
        version_id=spec.version.version_id,
        spec_hash=spec.input_hash,
        engine_version=ENGINE_VERSION,
        stage=stage,
        n_runs=n_runs,
        seed=seed,
        n_analogues=len(spec.analogues),
        targets=[
            WorldTargetBands(target_id=t.target_id, unit=band_unit(t.row.yardstick_for), move=m)
            for t, m in zip(spec.targets, targets, strict=True)
        ],
        channels=[
            WorldChannelBands(
                channel=c,
                unit=band_unit(c),
                n_eff=plan.n_eff[c],
                analogue_event_ids=plan.analogue_ids[c],
                move=m,
            )
            for c, m in zip(CHANNELS, channels, strict=True)
        ],
    )


def simulate_version(
    spec: WorldSpec,
    stage: Stage,
    n_runs: int,
    registry: WorldRegistry = SHIPPED_WORLD_REGISTRY,
    path: RecordPath = "mix",
) -> WorldVersionResult:
    seed = world_seed(spec.input_hash, stage, n_runs)
    return replay_world(spec, seed, n_runs, stage, registry, path)


def simulate_world(
    specs: Sequence[WorldSpec],
    stage: Stage,
    n_runs: int,
    registry: WorldRegistry = SHIPPED_WORLD_REGISTRY,
    path: RecordPath = "mix",
) -> WorldResult:
    if not specs:
        raise InvalidSpecError("a world run needs at least one version spec")
    one_event = all(s.event == specs[0].event for s in specs)
    ids = sorted(s.version.version_id for s in specs)
    if not one_event or len(set(ids)) != len(ids):
        raise InvalidSpecError("a world run holds one spec per version of one event")
    ordered = sorted(specs, key=lambda s: s.version.version_id)
    versions = [simulate_version(s, stage, n_runs, registry, path) for s in ordered]
    return WorldResult(
        event_id=ordered[0].event.event_id,
        versions=versions,
        across_versions=across_versions(versions),
    )
