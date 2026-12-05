import re

import pytest

from ripple_contracts.enums import Stage
from ripple_contracts.models import CONTRACT_VERSION, ScenarioSpec, Snapshot, TextTemplate
from ripple_contracts.protocols import Engine
from ripple_contracts.testing import InMemoryKB, make_shock
from ripple_engine import ENGINE_VERSION, MonteCarloEngine, create_engine, priors
from ripple_engine.errors import InvalidSpecError
from ripple_engine.ids import PRICED_IN
from ripple_engine.spec_builder import with_hash
from ripple_engine.testing import beta, set_slot

TOKEN = re.compile(r"\{\{[^{}]+\}\}")


def templates(snapshot: Snapshot) -> list[TextTemplate]:
    found = [t for n in snapshot.nodes for t in (n.why, n.watch)]
    found += [e.text for e in snapshot.timeline]
    found += [c.text for c in snapshot.chapters]
    found += [m.text for p in snapshot.players for m in p.moves]
    return found


def test_create_engine_satisfies_the_protocol() -> None:
    engine: Engine = create_engine()
    assert engine.version == ENGINE_VERSION == "0.1.0"
    assert isinstance(engine, MonteCarloEngine)


def test_snapshot_is_contract_valid(any_spec: ScenarioSpec) -> None:
    snapshot = create_engine().simulate(any_spec, Stage.FINAL, 3, 1500)
    again = Snapshot.model_validate_json(snapshot.model_dump_json())
    assert again == snapshot
    assert snapshot.snapshot_id == f"{any_spec.run_id}:v3"
    assert snapshot.contract_version == CONTRACT_VERSION
    assert snapshot.spec_hash == any_spec.input_hash
    assert snapshot.n_runs == 1500
    assert not snapshot.preliminary
    assert snapshot.nodes[0].entity_id == any_spec.shock.target_id
    assert [n.rank for n in snapshot.nodes] == list(range(len(snapshot.nodes)))
    assert all(len(n.effect.p50) == len(any_spec.grid) for n in snapshot.nodes)
    assert snapshot.meta.flags == []


def test_every_reference_resolves(any_spec: ScenarioSpec) -> None:
    engine = create_engine()
    snapshot = engine.simulate(any_spec, Stage.V0, 1, 800)
    kb = InMemoryKB()
    refs = {r for t in templates(snapshot) for r in t.refs}
    assert refs
    for ref in sorted(refs):
        assert engine.provenance(any_spec, snapshot, ref, kb).value_id == ref
    for template in templates(snapshot):
        assert sorted(set(TOKEN.findall(template.text))) == sorted(
            "{{" + r + "}}" for r in set(template.refs)
        )


def test_texts_carry_no_digits(any_spec: ScenarioSpec) -> None:
    engine = create_engine()
    changed = set_slot(any_spec, PRICED_IN, beta(0.4, 10.0))
    first = engine.simulate(any_spec, Stage.V0, 1, 800)
    second = engine.simulate(changed, Stage.V1, 2, 900, previous=first)
    items = engine.diff(any_spec, first, changed, second)
    assert items
    texts = templates(second) + [d.cause for d in items]
    for template in texts:
        assert not re.search(r"\d", TOKEN.sub("", template.text)), template.text
    labels = [d.label for n in second.nodes for d in n.drivers]
    assert not any(re.search(r"\d", label) for label in labels)


def test_identical_inputs_give_identical_json(key_spec: ScenarioSpec) -> None:
    first = create_engine().simulate(key_spec, Stage.FINAL, 1, 700)
    second = create_engine().simulate(key_spec, Stage.FINAL, 1, 700)
    assert first.model_dump_json() == second.model_dump_json()


def test_preliminary_flags_and_errors(key_spec: ScenarioSpec) -> None:
    engine = create_engine()
    assert engine.simulate(key_spec, Stage.V0, 0, 50).preliminary
    with pytest.raises(InvalidSpecError):
        engine.simulate(key_spec, Stage.V0, 0, 0)


def test_few_analogues_flag() -> None:
    engine = create_engine()
    spec = engine.build_spec(make_shock(), InMemoryKB(), "run_000000000009")
    spec = with_hash(spec.model_copy(update={"events": spec.events[:2]}))
    assert engine.simulate(spec, Stage.V0, 0, 100).meta.flags == ["few_analogues"]


def test_priced_in_conflict_flag() -> None:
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
    spec = with_hash(spec.model_copy(update={"events": events}))
    hub = engine.simulate(spec, Stage.V0, 0, 400).nodes[0]
    assert hub.flags == ["priced_in_conflict"]


def test_engine_holds_no_state(key_spec: ScenarioSpec) -> None:
    engine = create_engine()
    engine.simulate(key_spec, Stage.V0, 0, 10)
    assert vars(engine) == {}


def test_input_hash_is_verified(key_spec: ScenarioSpec) -> None:
    engine = create_engine()
    tampered = key_spec.model_copy(update={"slots": key_spec.slots[1:]})
    relabelled = key_spec.model_copy(update={"input_hash": "0" * 64})
    for spec in (tampered, relabelled):
        with pytest.raises(InvalidSpecError, match="input hash"):
            engine.simulate(spec, Stage.V0, 0, 10)
        with pytest.raises(InvalidSpecError, match="input hash"):
            engine.coverage(spec)


def test_old_specs_replay_after_a_prior_change(
    key_spec: ScenarioSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = create_engine().simulate(key_spec, Stage.FINAL, 1, 500)
    rows = tuple(
        (name, kind, {"mu": 2.0, "sigma": 0.1} if name == "kappa_supplier" else params, note)
        for name, kind, params, note in priors.PRIOR_ROWS
    )
    monkeypatch.setattr(priors, "PRIOR_ROWS", rows)
    after = create_engine().simulate(key_spec, Stage.FINAL, 1, 500)
    assert after.model_dump_json() == before.model_dump_json()
    rebuilt = create_engine().build_spec(key_spec.shock, InMemoryKB(), key_spec.run_id)
    assert rebuilt.input_hash != key_spec.input_hash


def test_missing_parameters_are_rejected(key_spec: ScenarioSpec) -> None:
    params = [p for p in key_spec.params if p.name != "kappa_rev"]
    spec = with_hash(key_spec.model_copy(update={"params": params}))
    with pytest.raises(InvalidSpecError, match="kappa_rev"):
        create_engine().simulate(spec, Stage.V0, 0, 10)


def test_player_members_must_be_spec_nodes(key_spec: ScenarioSpec) -> None:
    player = key_spec.players[0]
    outsider = player.model_copy(update={"member_ids": [*player.member_ids, "googl"]})
    spec = with_hash(key_spec.model_copy(update={"players": [outsider]}))
    with pytest.raises(InvalidSpecError, match="googl"):
        create_engine().simulate(spec, Stage.V0, 0, 10)


def test_chapter_names_are_escaped(key_spec: ScenarioSpec) -> None:
    hub = key_spec.nodes[0]
    entity = hub.entity.model_copy(update={"short_name": "A<b>&Co"})
    nodes = [hub.model_copy(update={"entity": entity}), *key_spec.nodes[1:]]
    spec = with_hash(key_spec.model_copy(update={"nodes": nodes}))
    snapshot = create_engine().simulate(spec, Stage.V0, 0, 50)
    for chapter in snapshot.chapters:
        assert re.fullmatch(r"<b>[^<>]+</b>[^<>]*", chapter.text.text), chapter.text.text
    assert any("A&lt;b&gt;&amp;Co" in c.text.text for c in snapshot.chapters)
    assert snapshot.created_at == spec.created_at


def braced(spec: ScenarioSpec, mark: str) -> ScenarioSpec:
    nodes = [
        n.model_copy(
            update={
                "entity": n.entity.model_copy(update={"short_name": n.entity.short_name + mark})
            }
        )
        for n in spec.nodes
    ]
    player = spec.players[0]
    actions = [a.model_copy(update={"label": a.label + mark}) for a in player.actions]
    player = player.model_copy(update={"name": player.name + mark, "actions": actions})
    slots = [s.model_copy(update={"label": s.label + mark}) for s in spec.slots]
    return with_hash(spec.model_copy(update={"nodes": nodes, "players": [player], "slots": slots}))


def test_braces_in_names_never_become_references(key_spec: ScenarioSpec) -> None:
    ref = "n:x:e:p50:final"
    spec = braced(key_spec, "{{" + ref + "}}")
    changed = set_slot(spec, PRICED_IN, beta(0.4, 10.0))
    engine = create_engine()
    first = engine.simulate(spec, Stage.V0, 0, 500)
    second = engine.simulate(changed, Stage.V1, 1, 500, previous=first)
    items = engine.diff(spec, first, changed, second)
    found = templates(second) + [i.cause for i in items]
    assert items
    assert any(f"(({ref}))" in t.text for t in [i.cause for i in items])
    assert any(f"(({ref}))" in t.text for t in templates(second))
    for text in found:
        assert ref not in text.refs
        assert "{{" + ref not in text.text
