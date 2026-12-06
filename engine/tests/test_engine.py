import pytest

from ripple_contracts.dists import Normal, NormalParams
from ripple_contracts.enums import DistKind, Stage
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.results import SimResult
from ripple_engine import create_engine
from ripple_engine.errors import InvalidSpecError
from ripple_engine.params import priors
from ripple_engine.spec.build import with_hash
from ripple_engine.version import ENGINE_VERSION
from ripple_testing import InMemoryKB, make_shock


def test_result_is_contract_valid(any_spec: ScenarioSpec) -> None:
    result = create_engine().simulate(any_spec, Stage.FINAL, 1500)
    assert SimResult.model_validate_json(result.model_dump_json()) == result
    assert result.spec_hash == any_spec.input_hash
    assert result.engine_version == ENGINE_VERSION == "0.1.0"
    assert (result.stage, result.n_runs) == (Stage.FINAL, 1500)
    assert [n.entity_id for n in result.nodes] == [n.entity.entity_id for n in any_spec.nodes]
    assert all(len(n.effect.p50) == len(any_spec.grid) for n in result.nodes)
    assert not result.few_analogues
    assert not any(n.priced_in_conflict for n in result.nodes)


def test_few_analogues_flag() -> None:
    engine = create_engine()
    spec = engine.build_spec(make_shock(), InMemoryKB(), "run_000000000009")
    spec = with_hash(spec.model_copy(update={"events": spec.events[:2]}))
    assert engine.simulate(spec, Stage.V0, 100).few_analogues


def conflicted_spec() -> ScenarioSpec:
    engine = create_engine()
    spec = engine.build_spec(make_shock(), InMemoryKB(), "run_000000000009")
    shock = spec.shock.model_copy(update={"priced_in_prior": 0.6})
    events = [
        e.model_copy(
            update={"reactions": [r.model_copy(update={"z": r.z * 12}) for r in e.reactions]}
        )
        for e in spec.events
    ]
    spec = engine.build_spec(shock, InMemoryKB(), "run_000000000009")
    return with_hash(spec.model_copy(update={"events": events}))


def test_priced_in_conflict_flag() -> None:
    nodes = create_engine().simulate(conflicted_spec(), Stage.V0, 400).nodes
    assert nodes[0].priced_in_conflict
    assert not any(n.priced_in_conflict for n in nodes[1:])


def test_input_hash_is_verified(key_spec: ScenarioSpec) -> None:
    engine = create_engine()
    tampered = key_spec.model_copy(update={"slots": key_spec.slots[1:]})
    relabelled = key_spec.model_copy(update={"input_hash": "0" * 64})
    for spec in (tampered, relabelled):
        with pytest.raises(InvalidSpecError, match="input hash"):
            engine.simulate(spec, Stage.V0, 10)
        with pytest.raises(InvalidSpecError, match="input hash"):
            engine.coverage(spec)


def test_old_specs_replay_after_a_prior_change(
    key_spec: ScenarioSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = create_engine().simulate(key_spec, Stage.FINAL, 500)
    moved = Normal(kind=DistKind.NORMAL, params=NormalParams(mu=2.0, sigma=0.1))
    rows = tuple(
        (name, moved if name == "kappa_supplier" else dist, note)
        for name, dist, note in priors.PRIOR_ROWS
    )
    monkeypatch.setattr(priors, "PRIOR_ROWS", rows)
    after = create_engine().simulate(key_spec, Stage.FINAL, 500)
    assert after.model_dump_json() == before.model_dump_json()
    rebuilt = create_engine().build_spec(key_spec.shock, InMemoryKB(), key_spec.run_id)
    assert rebuilt.input_hash != key_spec.input_hash


def test_invalid_inputs_are_rejected_before_a_run(
    key_spec: ScenarioSpec, invalid_specs: list[tuple[ScenarioSpec, str]]
) -> None:
    engine = create_engine()
    with pytest.raises(InvalidSpecError, match="at least one run"):
        engine.simulate(key_spec, Stage.V0, 0)
    for spec, problem in invalid_specs:
        with pytest.raises(InvalidSpecError, match=problem):
            engine.simulate(spec, Stage.V0, 10)
