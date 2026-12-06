from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import ShockClass
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import MAGNITUDE
from ripple_engine import create_engine, verify_hash
from ripple_testing import InMemoryKB, make_shock


def test_the_view_words_an_engine_spec_exactly_like_the_committed_fixtures(
    any_spec: ScenarioSpec,
) -> None:
    shock = make_shock(ShockClass(any_spec.shock.shock_class))
    built = create_engine().build_spec(shock, InMemoryKB(), any_spec.run_id)
    viewer = SnapshotViewer()
    labelled = viewer.label(built)
    assert labelled.model_dump_json() == any_spec.model_dump_json()
    verify_hash(labelled)
    assert viewer.label(labelled) == labelled


def test_an_unstated_cut_size_is_labelled_as_assumed() -> None:
    shock = make_shock(ShockClass.CUSTOMER_SPEND_CUT).model_copy(update={"magnitude": None})
    built = create_engine().build_spec(shock, InMemoryKB(), "run_000000000003")
    slots = {s.slot_id: s for s in SnapshotViewer().label(built).slots}
    assert slots[str(MAGNITUDE)].label == "Size of the spending cut (assumed)"
