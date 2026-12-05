import re

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from ripple_app.view.diff import diff
from ripple_app.view.provenance import provenance
from ripple_app.view.snapshot import compose
from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import Stage
from ripple_contracts.models import CONTRACT_VERSION, ScenarioSpec, Snapshot, TextTemplate
from ripple_contracts.results import NodeResult, SimResult
from ripple_engine import create_engine
from ripple_engine.errors import InvalidSpecError
from ripple_engine.ids import PRICED_IN
from ripple_engine.spec_builder import with_hash
from ripple_testing import InMemoryKB, make_shock, make_snapshot
from ripple_testing.engine import beta, point, set_slot

TOKEN = re.compile(r"\{\{[^{}]+\}\}")


def templates(snapshot: Snapshot) -> list[TextTemplate]:
    found = [t for n in snapshot.nodes for t in (n.why, n.watch)]
    found += [e.text for e in snapshot.timeline]
    found += [c.text for c in snapshot.chapters]
    found += [m.text for p in snapshot.players for m in p.moves]
    return found


def test_snapshot_is_contract_valid(any_spec: ScenarioSpec) -> None:
    snapshot = make_snapshot(any_spec, Stage.FINAL, 3, 1500)
    again = Snapshot.model_validate_json(snapshot.model_dump_json())
    assert again == snapshot
    assert snapshot.snapshot_id == f"{any_spec.run_id}:v3"
    assert snapshot.contract_version == CONTRACT_VERSION
    assert snapshot.spec_hash == any_spec.input_hash
    assert snapshot.engine_version == create_engine().version
    assert snapshot.n_runs == 1500
    assert not snapshot.preliminary
    assert snapshot.nodes[0].entity_id == any_spec.shock.target_id
    assert [n.rank for n in snapshot.nodes] == list(range(len(snapshot.nodes)))
    assert all(len(n.effect.p50) == len(any_spec.grid) for n in snapshot.nodes)
    assert snapshot.meta.flags == []


def test_early_stages_are_preliminary(key_spec: ScenarioSpec) -> None:
    assert make_snapshot(key_spec, Stage.V0, 0, 50).preliminary


def test_every_reference_resolves(any_spec: ScenarioSpec) -> None:
    snapshot = make_snapshot(any_spec, Stage.V0, 1, 800)
    kb = InMemoryKB()
    refs = {r for t in templates(snapshot) for r in t.refs}
    assert refs
    for ref in sorted(refs):
        assert provenance(any_spec, snapshot, ref, kb).value_id == ref
    for template in templates(snapshot):
        assert sorted(set(TOKEN.findall(template.text))) == sorted(
            "{{" + r + "}}" for r in set(template.refs)
        )


def test_texts_carry_no_digits(any_spec: ScenarioSpec) -> None:
    changed = set_slot(any_spec, PRICED_IN, beta(0.4, 10.0))
    first = make_snapshot(any_spec, Stage.V0, 1, 800)
    second = make_snapshot(changed, Stage.V1, 2, 900, first)
    items = diff(any_spec, first, changed, second)
    assert items
    texts = templates(second) + [d.cause for d in items]
    for template in texts:
        assert not re.search(r"\d", TOKEN.sub("", template.text)), template.text
    labels = [d.label for n in second.nodes for d in n.drivers]
    assert not any(re.search(r"\d", label) for label in labels)


def test_flags_are_named() -> None:
    spec = create_engine().build_spec(make_shock(), InMemoryKB(), "run_000000000009")
    few = with_hash(spec.model_copy(update={"events": spec.events[:2]}))
    assert make_snapshot(few, Stage.V0, 0, 100).meta.flags == ["few_analogues"]
    result = create_engine().simulate(spec, Stage.V0, 100)
    hub = result.nodes[0].model_copy(update={"priced_in_conflict": True})
    shown = compose(
        spec, result.model_copy(update={"nodes": [hub, *result.nodes[1:]]}), 0, None, ""
    )
    assert [n.flags for n in shown.nodes[:2]] == [["priced_in_conflict"], []]


def test_chapter_names_are_escaped(key_spec: ScenarioSpec) -> None:
    hub = key_spec.nodes[0]
    entity = hub.entity.model_copy(update={"short_name": "A<b>&Co"})
    nodes = [hub.model_copy(update={"entity": entity}), *key_spec.nodes[1:]]
    spec = with_hash(key_spec.model_copy(update={"nodes": nodes}))
    snapshot = make_snapshot(spec, Stage.V0, 0, 50)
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
    first = make_snapshot(spec, Stage.V0, 0, 500)
    second = make_snapshot(changed, Stage.V1, 1, 500, first)
    items = diff(spec, first, changed, second)
    found = templates(second) + [i.cause for i in items]
    assert items
    assert any(f"(({ref}))" in t.text for t in [i.cause for i in items])
    assert any(f"(({ref}))" in t.text for t in templates(second))
    for text in found:
        assert ref not in text.refs
        assert "{{" + ref not in text.text


PROPERTY = settings(
    max_examples=8, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)


@PROPERTY
@given(data=st.data(), confidence=st.floats(min_value=0.0, max_value=1.0))
def test_confidence_follows_slot_confidence(
    any_spec: ScenarioSpec, data: st.DataObject, confidence: float
) -> None:
    slot = data.draw(st.sampled_from([s for s in any_spec.slots if s.dist is not None]))
    surer = set_slot(any_spec, slot.slot_id, slot.dist, confidence=max(confidence, slot.confidence))
    old = {n.entity_id: n.confidence for n in make_snapshot(any_spec, Stage.V0, 0, 50).nodes}
    new = make_snapshot(surer, Stage.V0, 0, 50).nodes
    assert all(n.confidence >= old[n.entity_id] for n in new)
    assert np.isfinite([n.confidence for n in new]).all()


def test_a_result_must_belong_to_its_spec(key_spec: ScenarioSpec, cut_spec: ScenarioSpec) -> None:
    engine = create_engine()
    other = set_slot(key_spec, PRICED_IN, point(0.9))
    for spec in (other, cut_spec):
        result = engine.simulate(spec, Stage.V0, 50)
        with pytest.raises(InvalidSpecError, match="result is for spec"):
            SnapshotViewer().snapshot(key_spec, result, 1, None, engine.version)
    own = engine.simulate(key_spec, Stage.V0, 50)
    for nodes in (own.nodes[1:], [*own.nodes, own.nodes[0]], [*own.nodes[1:], stranger_node(own)]):
        broken = own.model_copy(update={"nodes": nodes})
        with pytest.raises(InvalidSpecError, match="nodes do not match"):
            compose(key_spec, broken, 1, None, engine.version)
    reordered = own.model_copy(update={"nodes": list(reversed(own.nodes))})
    assert compose(key_spec, reordered, 1, None, "") == compose(key_spec, own, 1, None, "")


def stranger_node(result: SimResult) -> NodeResult:
    return result.nodes[0].model_copy(update={"entity_id": "zzzz"})
