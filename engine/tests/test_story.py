from ripple_contracts.enums import Calendar, SlotStatus, TimelineKind
from ripple_contracts.models import ScenarioSpec, Snapshot
from ripple_engine.story import CHAPTER_WINDOWS, chapters, grid_index, meta, timeline


def test_grid_index(key_spec: ScenarioSpec) -> None:
    assert grid_index(key_spec, 0.25) == 1
    assert grid_index(key_spec, 23.5) == 10
    assert grid_index(key_spec, 2.6) == 3


def test_timeline_and_chapters(key_snapshot: Snapshot, key_spec: ScenarioSpec) -> None:
    events = key_snapshot.timeline
    assert events[0].kind == TimelineKind.SHOCK
    assert [e.t_hours for e in events] == sorted(e.t_hours for e in events)
    assert any(e.kind == TimelineKind.AGENT and e.player_id == "peer_buyers" for e in events)
    assert any(e.text.text == "Tokyo and Seoul open." for e in events)
    tags = [(c.a_hours, c.b_hours, c.tag) for c in key_snapshot.chapters]
    assert tags == list(CHAPTER_WINDOWS)
    assert "SK Hynix reacts" in key_snapshot.chapters[2].text.text


def test_story_without_player_or_asia(key_snapshot: Snapshot, key_spec: ScenarioSpec) -> None:
    us_nodes = [
        n.model_copy(update={"entity": n.entity.model_copy(update={"calendar": Calendar.US})})
        for n in key_spec.nodes
    ]
    spec = key_spec.model_copy(update={"nodes": us_nodes})
    found = chapters(spec, key_snapshot.nodes, None)
    assert "waits for New York" in found[2].text.text
    assert "first week" in found[5].text.text
    tw = [
        n.model_copy(update={"entity": n.entity.model_copy(update={"calendar": Calendar.TW})})
        for n in key_spec.nodes
    ]
    texts = [
        e.text.text
        for e in timeline(key_spec.model_copy(update={"nodes": tw}), key_snapshot.nodes, [])
    ]
    assert "Taipei opens." in texts
    assert "Tokyo and Seoul open." not in texts


def test_meta_counts_sources_and_unfilled(key_spec: ScenarioSpec) -> None:
    slots = [
        s.model_copy(update={"status": SlotStatus.UNFILLED})
        if s.slot_id == "shock:priced_in"
        else s
        for s in key_spec.slots
    ]
    found = meta(key_spec.model_copy(update={"slots": slots}), ["few_analogues"])
    assert found.n_sources == 16
    assert found.unfilled_slot_ids == ["shock:priced_in"]
    assert found.flags == ["few_analogues"]
    assert found.clock_label == "Monday's close"
