from functools import cache

import numpy as np
import pytest

from ripple_contracts.enums import Stage
from ripple_contracts.world import (
    Channel,
    ChannelReach,
    Horizon,
    Horizons,
    RecordRule,
    WorldMove,
    WorldSpec,
    WorldTarget,
    neutral_judgement,
    with_world_hash,
)
from ripple_engine import (
    SHIPPED_WORLD_REGISTRY,
    InvalidSpecError,
    WorldRegistry,
    WorldVersionResult,
    replay_world,
    simulate_version,
    simulate_world,
    unconverged_targets,
    with_world_registry,
)
from ripple_engine.kernels.factor import simulate_factor
from ripple_engine.params.draws import Streams
from ripple_engine.world.compile import CHANNELS, compile_world
from ripple_engine.world.result import p14_tolerance
from ripple_testing.world_fakes import fake_catalogue, fake_library
from ripple_testing.world_fixture import make_world_spec, us_iran_conflict_specs, us_iran_event

RUNS = 10_000
SEED = 20261205
PLANT = 0.25
RESEEDINGS = 10


@cache
def specs() -> tuple[WorldSpec, ...]:
    return tuple(with_world_registry(s, SHIPPED_WORLD_REGISTRY) for s in us_iran_conflict_specs())


def spec_of(version_id: str) -> WorldSpec:
    return next(s for s in specs() if s.version.version_id == version_id)


def with_rule(version_id: str, rule: RecordRule) -> tuple[WorldSpec, WorldRegistry]:
    registry = SHIPPED_WORLD_REGISTRY.model_copy(update={"record_rule": rule})
    spec = make_world_spec(us_iran_event(), version_id, fake_catalogue(), fake_library(), rule)
    return with_world_registry(spec, registry), registry


def with_targets(spec: WorldSpec, targets: list[WorldTarget]) -> WorldSpec:
    return with_world_hash(spec.model_copy(update={"targets": targets}))


def p50(move: WorldMove, horizon: Horizon) -> float:
    return {Horizon.H1: move.h1, Horizon.H5: move.h5, Horizon.H20: move.h20}[horizon].p50[0]


def bands(result: WorldVersionResult) -> str:
    return "".join(t.model_dump_json() for t in [*result.targets, *result.channels])


def test_the_same_specs_give_the_same_bytes() -> None:
    first = simulate_world(specs(), Stage.FINAL, RUNS)
    again = simulate_world(list(reversed(specs())), Stage.FINAL, RUNS)
    assert first.model_dump_json() == again.model_dump_json()
    assert [v.version_id for v in first.versions] == ["de_escalation", "escalation", "yours"]


def test_zero_record_weights_give_exactly_the_channel_only_path() -> None:
    spec, registry = with_rule("yours", RecordRule(gamma=1.0, min_events=99))
    assert all(t.record_weight == 0.0 for t in spec.targets)
    assert any(t.record_weight > 0.0 for t in spec_of("yours").targets)
    zero = replay_world(spec, SEED, RUNS, registry=registry)
    channel_only = replay_world(spec_of("yours"), SEED, RUNS, path="channel")
    mixed = replay_world(spec_of("yours"), SEED, RUNS)
    assert bands(zero) == bands(channel_only) != bands(mixed)


def test_a_pure_market_beta_target_equals_its_market_part() -> None:
    spec = spec_of("yours")
    zeros = dict.fromkeys(Channel, 0.0)
    planted = [
        t.model_copy(
            update={
                "sensitivity": t.sensitivity.model_copy(
                    update={"coefficients": {**zeros, Channel.EQUITY_RISK: 1.1}}
                )
            }
        )
        if t.target_id == "stk_meridian_bank"
        else t
        for t in spec.targets
    ]
    plan = compile_world(with_targets(spec, planted), SHIPPED_WORLD_REGISTRY.prior_events)
    outcome = simulate_factor(plan.model, Streams(SEED), RUNS, "channel")
    pure = [plan.model.target_ids.index(i) for i in ("idx_sp500", "stk_meridian_bank")]
    oil = plan.model.target_ids.index("yd_brent")
    for t in pure:
        assert np.array_equal(outcome.channel_part[:, t], outcome.market_part[:, t])
        assert np.array_equal(
            outcome.targets[:, t], outcome.market_part[:, t] + outcome.residual[:, t]
        )
    assert not np.array_equal(outcome.channel_part[:, oil], outcome.market_part[:, oil])


def test_reach_no_makes_a_channel_contribute_nothing() -> None:
    spec = spec_of("yours")
    switched = [
        neutral_judgement("yours", Channel.OIL, ChannelReach.NO) if j.channel is Channel.OIL else j
        for j in spec.judgements
    ]
    off = with_world_hash(spec.model_copy(update={"judgements": switched}))
    without_oil = [
        t.model_copy(
            update={
                "sensitivity": t.sensitivity.model_copy(
                    update={
                        "coefficients": {
                            c: v
                            for c, v in t.sensitivity.coefficients.items()
                            if c is not Channel.OIL
                        }
                    }
                )
            }
        )
        for t in spec.targets
    ]
    by_hand = replay_world(with_targets(spec, without_oil), SEED, RUNS)
    switched_off = replay_world(off, SEED, RUNS)
    original = replay_world(spec, SEED, RUNS)
    oil = next(c for c in switched_off.channels if c.channel is Channel.OIL)
    assert {v for b in (oil.move.h1, oil.move.h5, oil.move.h20) for v in b.p05 + b.p95} == {0.0}
    assert switched_off.targets == by_hand.targets
    assert switched_off.target("sec_energy") != original.target("sec_energy")


def test_a_planted_record_dominates_when_its_weight_is_high() -> None:
    spec, registry = with_rule("yours", RecordRule(gamma=1.0, k=1e-9, cap=1.0))
    planted = []
    for target in spec.targets:
        if target.target_id == "stk_northwind_air":
            entries = [
                e.model_copy(update={"move": Horizons(h1=PLANT, h5=PLANT, h20=PLANT)})
                for e in target.record.entries
            ]
            target = target.model_copy(
                update={"record": target.record.model_copy(update={"entries": entries})}
            )
        planted.append(target)
    heavy = with_targets(spec, planted)
    assert next(t for t in heavy.targets if t.target_id == "stk_northwind_air").record_weight > 0.99
    mixed = simulate_version(heavy, Stage.FINAL, RUNS, registry=registry)
    channel = simulate_version(heavy, Stage.FINAL, RUNS, registry=registry, path="channel")
    for h in Horizon:
        planted_p50 = p50(mixed.target("stk_northwind_air"), h)
        assert planted_p50 > 0.6 * PLANT * 100
        assert planted_p50 - p50(channel.target("stk_northwind_air"), h) > 0.6 * PLANT * 100


def test_versions_are_simulated_apart_and_differ() -> None:
    together = simulate_world(specs(), Stage.FINAL, RUNS)
    for spec in specs():
        alone = simulate_world([spec], Stage.FINAL, RUNS)
        assert alone.versions[0] == together.version(spec.version.version_id)
        assert alone.across_versions == []
    seeds = {v.seed for v in together.versions}
    assert len(seeds) == len(together.versions)
    moved = {
        t: {p50(v.target(t), Horizon.H5) for v in together.versions}
        for t in (x.target_id for x in together.versions[0].targets)
    }
    assert all(len(values) > 1 for values in moved.values())
    assert [a.target_id for a in together.across_versions] == sorted(moved)


def without_history(spec: WorldSpec) -> WorldSpec:
    targets = [
        t.model_copy(
            update={"record": t.record.model_copy(update={"entries": []}), "record_weight": 0.0}
        )
        for t in spec.targets
    ]
    kept = [k.model_copy(update={"record_weight": 0.0}) for k in spec.selection.kept]
    update = {
        "analogues": [],
        "channel_moves": [],
        "targets": targets,
        "selection": spec.selection.model_copy(update={"kept": kept}),
    }
    return with_world_hash(spec.model_copy(update=update))


def test_a_version_run_refuses_foreign_mixed_or_empty_specs() -> None:
    raw = us_iran_conflict_specs()[0]
    with pytest.raises(InvalidSpecError, match="registry"):
        simulate_version(raw, Stage.V1, 100)
    invalid = specs()[0].model_copy(update={"channel_priors": specs()[0].channel_priors[::-1]})
    with pytest.raises(InvalidSpecError, match="not valid"):
        simulate_version(invalid, Stage.V1, 100)
    tampered = specs()[0].model_copy(update={"pipeline_version": "tampered"})
    with pytest.raises(InvalidSpecError, match="hash"):
        simulate_version(tampered, Stage.V1, 100)
    with pytest.raises(InvalidSpecError, match="one spec per version"):
        simulate_world([specs()[0], specs()[0]], Stage.V1, 100)
    other = specs()[1].event.model_copy(update={"title": "Another event"})
    renamed = with_world_hash(specs()[1].model_copy(update={"event": other}))
    with pytest.raises(InvalidSpecError, match="one spec per version"):
        simulate_world([specs()[0], renamed], Stage.V1, 100)
    with pytest.raises(InvalidSpecError, match="analogue"):
        simulate_version(without_history(specs()[0]), Stage.V1, 100)


def test_the_record_draw_ignores_each_channels_history_choice() -> None:
    spec = spec_of("yours")
    events = [a.event_id for a in spec.analogues][::2]
    thinned = [
        m for m in spec.channel_moves if not (m.channel is Channel.OIL and m.event_id in events)
    ]
    patchy = with_world_hash(spec.model_copy(update={"channel_moves": thinned}))
    prior_events = SHIPPED_WORLD_REGISTRY.prior_events
    full, gappy = (compile_world(s, prior_events) for s in (spec, patchy))
    assert full.n_eff[Channel.OIL] > gappy.n_eff[Channel.OIL]
    outcome = simulate_factor(full.model, Streams(SEED), RUNS)
    again = simulate_factor(gappy.model, Streams(SEED), RUNS)
    assert np.array_equal(outcome.on_record, again.on_record)
    oil = CHANNELS.index(Channel.OIL)
    covered = gappy.model.present[again.analogue, oil]
    history = again.from_history[:, oil]
    for t, weight in enumerate(gappy.model.record_weight):
        taken = again.on_record[:, t]
        assert taken[covered & history].mean() == pytest.approx(weight, abs=0.02)
        assert taken[covered & ~history].mean() == pytest.approx(weight, abs=0.02)
        assert taken[~covered].mean() == pytest.approx(weight, abs=0.02)


def test_a_yield_row_comes_out_in_basis_points_from_its_own_record() -> None:
    spec = spec_of("yours")
    result = replay_world(spec, SEED, RUNS)
    units = {t.target_id: t.unit for t in result.targets}
    assert units.pop("yd_us10y") == "basis_points"
    assert set(units.values()) == {"percent"}
    assert {c.channel: c.unit for c in result.channels}[Channel.RATES] == "basis_points"
    plan = compile_world(spec, SHIPPED_WORLD_REGISTRY.prior_events)
    outcome = simulate_factor(plan.model, Streams(SEED), RUNS)
    t = plan.model.target_ids.index("yd_us10y")
    points = outcome.targets[:, t, 1]
    expected = float(np.quantile(points, 0.5)) * 100
    assert p50(result.target("yd_us10y"), Horizon.H5) == pytest.approx(expected, abs=1e-6)
    taken = outcome.on_record[:, t]
    assert taken.any()
    record = plan.model.record[t, outcome.analogue, :]
    assert np.array_equal(outcome.targets[taken, t, :], record[taken])


def test_p14_holds_per_target_and_version() -> None:
    worst = 0.0
    passed = 0
    pairs = 0
    for spec in specs():
        runs = [(simulate_version(spec, Stage.V1, 2000), simulate_version(spec, Stage.FINAL, RUNS))]
        for i in range(1, RESEEDINGS + 1):
            runs.append((replay_world(spec, 104_729 * i, 2000), replay_world(spec, 7919 * i, RUNS)))
        for quick, final in runs:
            pairs += 1
            passed += not unconverged_targets(quick, final)
            for fast, slow in zip(quick.targets, final.targets, strict=True):
                for h in Horizon:
                    gap = abs(p50(fast.move, h) - p50(slow.move, h))
                    worst = max(worst, gap / p14_tolerance(slow.move, h))
    assert passed >= 0.8 * pairs
    assert worst < 1.5
