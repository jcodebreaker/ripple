from ripple_app.view.viewer import SnapshotViewer
from ripple_contracts.enums import ShockClass
from ripple_contracts.models import ScenarioSpec
from ripple_contracts.refs import MAGNITUDE, THEME_GAIN
from ripple_engine import create_engine, verify_hash
from ripple_testing import InMemoryKB, make_shock
from ripple_testing.fake_judgement import fake_judgement_set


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


def test_judged_slots_are_worded_by_the_view(key_spec: ScenarioSpec) -> None:
    judged = create_engine().apply_judgements(key_spec, fake_judgement_set(key_spec))
    viewer = SnapshotViewer()
    labelled = viewer.label(judged)
    slots = {s.slot_id: s for s in labelled.slots}
    assert slots[str(THEME_GAIN)].label == "Whether the wider group moves with Nvidia on this shock"
    assert slots["edge:nvda>tsmc:supplier:reach"].label == (
        "Whether this shock reaches TSMC through Nvidia"
    )
    assert slots["edge:nvda>mu:supplier:gain"].label == (
        "How strongly this shock passes from Nvidia to Micron"
    )
    before = {s.slot_id: s.label for s in key_spec.slots}
    assert all(s.label == before[s.slot_id] for s in labelled.slots if s.slot_id in before)
    assert all(s.label for s in labelled.slots)
    assert viewer.label(labelled) == labelled
