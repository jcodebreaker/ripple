from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import PRICED_IN
from ripple_engine.sensitivity.diff import CAUSE_RUNS, attribute, replay
from ripple_testing.engine import beta, set_slot

SEED = 12345


def test_replay_is_deterministic(key_spec: ScenarioSpec) -> None:
    first = replay(key_spec, SEED, 300)
    assert first == replay(key_spec, SEED, 300)
    assert list(first.p50) == [n.entity.entity_id for n in key_spec.nodes]
    hub = key_spec.shock.target_id
    assert first.p10[hub] <= first.p50[hub] <= first.p90[hub]


def test_attribution_reverts_one_slot_at_a_time(key_spec: ScenarioSpec) -> None:
    changed = set_slot(key_spec, PRICED_IN, beta(0.3, 10.0))
    found = attribute(key_spec, changed, SEED, [str(PRICED_IN)])
    assert found.base == replay(changed, SEED, CAUSE_RUNS)
    assert found.whole == replay(key_spec, SEED, CAUSE_RUNS)
    assert list(found.passes) == [str(PRICED_IN)]
    assert found.passes[str(PRICED_IN)] != found.base
    assert attribute(key_spec, key_spec, SEED, []).base == found.whole
