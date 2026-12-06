import pytest
from pydantic import ValidationError

from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import ShockClass, Stage
from ripple_engine import create_engine
from ripple_engine.params.registry import SHIPPED_REGISTRY, Registry
from ripple_engine.params.wording import RoleName, Wording
from ripple_testing import InMemoryKB, make_shock

OUTAGE = "supplier_outage"


def _wording() -> Wording:
    words = SHIPPED_REGISTRY.words()
    key = words.templates[ShockClass.KEY_PERSON_DEPARTURE]
    assert key.player is not None
    player = key.player.model_copy(
        update={"names": (RoleName(when_role=None, name="Chip buyers"),)}
    )
    outage = key.model_copy(update={"analogues": "Past factory outages", "player": player})
    return words.model_copy(update={"templates": {**words.templates, OUTAGE: outage}})


def _with_outage(wording: Wording | None) -> Registry:
    key = SHIPPED_REGISTRY.template(ShockClass.KEY_PERSON_DEPARTURE)
    return Registry(
        link_kinds=SHIPPED_REGISTRY.link_kinds,
        templates=(*SHIPPED_REGISTRY.templates, key.model_copy(update={"id": OUTAGE})),
        hops=SHIPPED_REGISTRY.hops,
        wording=wording,
    )


def test_a_shock_type_defined_only_in_data_runs_end_to_end() -> None:
    registry = _with_outage(_wording())
    shock = make_shock().model_copy(update={"shock_class": OUTAGE, "title": "What if a fab shut?"})
    engine = create_engine(registry)
    spec = engine.build_spec(shock, InMemoryKB(), "outage-run")
    assert spec.registry.template.id == OUTAGE
    assert [p.name for p in spec.players] == ["Chip buyers"]
    spec = spec.model_copy(update={"slots": engine.coverage(spec)})
    result = engine.simulate(spec, Stage.V0, 400)
    snapshot = SnapshotViewer().snapshot(spec, result, 1, None)
    hub = next(n for n in result.nodes if n.entity_id == shock.target_id)
    assert any(abs(v) > 0.0 for v in hub.effect.p50)
    assert {n.entity_id for n in snapshot.nodes} == {n.entity.entity_id for n in spec.nodes}
    assert [p.player.player_id for p in snapshot.players] == ["peer_buyers"]


def test_a_shock_type_without_wording_is_refused() -> None:
    words = SHIPPED_REGISTRY.words()
    with pytest.raises(ValidationError, match=f"no wording for template {OUTAGE}"):
        _with_outage(words)
