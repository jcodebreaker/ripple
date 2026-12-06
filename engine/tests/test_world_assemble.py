import math
from collections.abc import Callable, Mapping, Sequence
from datetime import date

import pytest

from ripple_contracts.enums import Stage
from ripple_contracts.world import (
    WEIGHT_TOLERANCE,
    Catalogue,
    Channel,
    ChannelDirection,
    ChannelJudgement,
    ChannelPrior,
    ChannelReach,
    ChannelStrength,
    Confidence,
    EventLibrary,
    ExposureFactRef,
    Horizon,
    Horizons,
    RecordEntry,
    Ring,
    Scope,
    SelectionReason,
    WorldEvent,
    WorldSpec,
    WorldTables,
    channel_modifier,
    expected_multiplier,
    feature_mismatches,
    match_weight,
    neutral_judgement,
    with_event_id,
    world_spec_hash,
)
from ripple_engine import (
    LEFT_OUT_SHOWN,
    SHIPPED_WORLD_REGISTRY,
    InvalidSpecError,
    NoAnalogueError,
    WorldAssembly,
    assemble_world,
    expected_channel_moves,
    simulate_world,
)
from ripple_testing.world_fakes import FAKE_AS_OF, fake_catalogue, fake_library
from ripple_testing.world_fixture import (
    FIXTURE_CREATED_AT,
    FIXTURE_RUN_ID,
    us_iran_conflict_specs,
    us_iran_event,
)
from ripple_testing.world_tables import fixture_tables

PIPELINE = "world-fixture-1"
RUNS = 2_000
JADE = "jade_channel_conflict_2024_08"
GRANITE_START = date(2021, 8, 11)
BEFORE_GRANITE = date(2021, 8, 10)
STALE_DAY = date(2026, 11, 24)
EARLIER_FOUR = (
    "amber_gate_clash_2018_07",
    "cobalt_strait_standoff_2018_11",
    "ember_ridge_war_2019_03",
    "falcon_pier_strike_2019_07",
)
EXTRA_STOCKS = 16
COPIED = "stk_silica_logic"
RECORD_HEAVY = "stk_meridian_bank"
OIL_ROW = "stk_harbor_petroleum"


def event_with(**update: object) -> WorldEvent:
    return with_event_id(us_iran_event().model_copy(update={"named_targets": [], **update}))


def assemble(
    event: WorldEvent | None = None,
    catalogue: Catalogue | None = None,
    library: EventLibrary | None = None,
    tables: WorldTables | None = None,
    *,
    judgements: Mapping[str, Sequence[ChannelJudgement]] | None = None,
    exposure_facts: list[ExposureFactRef] | None = None,
    exclude_event: str | None = None,
    strictly_before: date | None = None,
) -> WorldAssembly:
    event = event or us_iran_event()
    catalogue = catalogue or fake_catalogue()
    library = library or fake_library()
    return assemble_world(
        event,
        catalogue,
        library,
        tables or fixture_tables(library, event.as_of, catalogue),
        run_id=FIXTURE_RUN_ID,
        created_at=FIXTURE_CREATED_AT,
        pipeline_version=PIPELINE,
        judgements=judgements,
        exposure_facts=exposure_facts or [],
        exclude_event=exclude_event,
        strictly_before=strictly_before,
    )


def kept(spec: WorldSpec) -> dict[str, SelectionReason]:
    return {k.target_id: k.reason for k in spec.selection.kept}


def by_ring(spec: WorldSpec) -> dict[Ring, int]:
    rings = [t.row.ring for t in spec.targets]
    return {ring: rings.count(ring) for ring in Ring}


def ranks(assembly: WorldAssembly) -> dict[str, float]:
    out: dict[str, float] = {}
    for spec in assembly.specs:
        rows = [(k.target_id, k.score) for k in spec.selection.kept]
        rows += [(r.target_id, r.score) for r in spec.selection.left_out]
        for target_id, score in rows:
            out[target_id] = max(out.get(target_id, 0.0), score)
    return out


def revalidated(tables: WorldTables, **update: object) -> WorldTables:
    return WorldTables.model_validate(tables.model_copy(update=update).model_dump())


def widened() -> tuple[Catalogue, WorldTables]:
    catalogue = fake_catalogue()
    tables = fixture_tables(fake_library())
    source = catalogue.row(COPIED)
    sensitivity = next(s for s in tables.sensitivities if s.target_id == COPIED)
    record = next(r for r in tables.records if r.target_id == COPIED)
    ids = [f"stk_copy_{i:02d}" for i in range(EXTRA_STOCKS)]
    rows = [
        source.model_copy(update={"target_id": t, "symbol": f"ZQ{i:02d}"})
        for i, t in enumerate(ids)
    ]
    wide = Catalogue(
        catalogue_version=catalogue.catalogue_version,
        rows=sorted([*catalogue.rows, *rows], key=lambda r: r.target_id),
    )
    sensitivities = [
        *tables.sensitivities,
        *(sensitivity.model_copy(update={"target_id": t}) for t in ids),
    ]
    records = [*tables.records, *(record.model_copy(update={"target_id": t}) for t in ids)]
    return wide, revalidated(
        tables,
        sensitivities=sorted(sensitivities, key=lambda s: s.target_id),
        records=sorted(records, key=lambda r: r.target_id),
    )


def record_heavy(tables: WorldTables, n_events: int) -> WorldTables:
    sensitivities = [
        s.model_copy(update={"coefficients": {Channel.EQUITY_RISK: 0.0}})
        if s.target_id == RECORD_HEAVY
        else s
        for s in tables.sensitivities
    ]
    record = next(r for r in tables.records if r.target_id == RECORD_HEAVY)
    swing = next(s for s in sensitivities if s.target_id == RECORD_HEAVY).swing.h5
    entries = [
        RecordEntry(
            event_id=e.event_id,
            move=Horizons(h1=0.0, h5=-3.0 * swing, h20=-3.0 * swing),
            end_session=e.end_session,
        )
        for e in record.entries[:n_events]
    ]
    heavy = record.model_copy(update={"entries": entries})
    records = [heavy if r.target_id == RECORD_HEAVY else r for r in tables.records]
    return revalidated(tables, sensitivities=sensitivities, records=records)


def yours_judgements() -> list[ChannelJudgement]:
    reach = SHIPPED_WORLD_REGISTRY.default_reach(us_iran_event().event_type)
    plain = [neutral_judgement("yours", c, r) for c, r in reach.items()]
    changed: dict[Channel, dict[str, object]] = {
        Channel.OIL: {"reach": ChannelReach.NO},
        Channel.GOLD_HAVEN: {
            "direction": ChannelDirection.OPPOSITE,
            "strength": ChannelStrength.STRONGER,
            "confidence": Confidence.HIGH,
        },
    }
    return [j.model_copy(update=changed.get(j.channel, {})) for j in plain]


def test_the_fixture_assembles_and_simulates_the_same_bytes_twice() -> None:
    first = assemble()
    again = assemble()
    assert [s.model_dump_json() for s in first.specs] == [s.model_dump_json() for s in again.specs]
    assert first.without_data == ()
    for spec in first.specs:
        assert spec.input_hash == world_spec_hash(spec)
        assert spec.registry_version == SHIPPED_WORLD_REGISTRY.registry_version
        assert spec.registry_sha256 == SHIPPED_WORLD_REGISTRY.sha256
        assert spec.record_rule == SHIPPED_WORLD_REGISTRY.record_rule
    result = simulate_world(list(first.specs), Stage.FINAL, RUNS)
    rerun = simulate_world(list(again.specs), Stage.FINAL, RUNS)
    assert result.model_dump_json() == rerun.model_dump_json()
    assert [v.version_id for v in result.versions] == ["de_escalation", "escalation", "yours"]


def test_assembled_specs_equal_the_hand_built_fixture_except_for_selection() -> None:
    built = {s.version.version_id: s for s in assemble().specs}
    for hand in us_iran_conflict_specs():
        spec = built[hand.version.version_id]
        assert spec.event == hand.event
        assert spec.analogues == hand.analogues
        assert spec.channel_moves == hand.channel_moves
        assert spec.channel_priors == hand.channel_priors
        assert spec.judgements == hand.judgements
        hand_targets = {t.target_id: t for t in hand.targets}
        shared = [t for t in spec.targets if t.target_id in hand_targets]
        assert len(shared) == len(hand_targets) - 3
        for target in shared:
            other = hand_targets[target.target_id]
            assert (target.row, target.sensitivity, target.record) == (
                other.row,
                other.sensitivity,
                other.record,
            )
            assert math.isclose(target.record_weight, other.record_weight, abs_tol=WEIGHT_TOLERANCE)
        assert by_ring(spec) == {Ring.MARKET: 5, Ring.GROUPS: 10, Ring.STOCKS: 5}


def test_scores_follow_the_engines_expected_channel_move() -> None:
    event, library = us_iran_event(), fake_library()
    version = event.version("yours")
    tables = fixture_tables(library)
    gamma, prior_events = (
        SHIPPED_WORLD_REGISTRY.record_rule.gamma,
        SHIPPED_WORLD_REGISTRY.prior_events,
    )
    matches = {
        e.event_id: match_weight(
            feature_mismatches(event.event_type, version.features, e.event_type, e.features), gamma
        )
        for e in library.events
    }
    shift = Horizons(h1=0.3, h5=0.3, h20=0.3)
    priors: dict[Channel, ChannelPrior] = {
        p.channel: p.model_copy(update={"news_mean": shift}) for p in tables.preferred_priors()
    }
    judged = yours_judgements()
    expected = expected_channel_moves(matches, tables.channel_moves, priors, judged, prior_events)
    mass = math.fsum(matches.values())
    keep = mass / (mass + prior_events)
    for judgement in judged:
        multiplier = expected_multiplier(channel_modifier(judgement), Horizon.H5)
        if multiplier == 0.0:
            assert judgement.channel not in expected
            continue
        moves = {
            m.event_id: m.move.h5 for m in tables.channel_moves if m.channel is judgement.channel
        }
        news = priors[judgement.channel].news_mean.h5
        mean = math.fsum(
            weight / mass * (keep * moves[k] + (1.0 - keep) * news if k in moves else news)
            for k, weight in matches.items()
        )
        hand = multiplier * mean * priors[judgement.channel].swing.h5
        assert math.isclose(expected[judgement.channel], hand, rel_tol=1e-12)
    assert Channel.OIL not in expected
    gold = next(j for j in judged if j.channel is Channel.GOLD_HAVEN)
    assert expected_multiplier(channel_modifier(gold), Horizon.H5) < 0.0

    plain = assemble().specs[2]
    spec = assemble(judgements={"yours": judged}).specs[2]
    assert plain.version.version_id == spec.version.version_id == "yours"
    own = {p.channel: p for p in spec.channel_priors}
    moves_now = expected_channel_moves(matches, spec.channel_moves, own, judged, prior_events)
    target = next(t for t in spec.targets if t.target_id == OIL_ROW)
    beta = target.sensitivity.coefficients
    hand_score = abs(math.fsum(beta.get(c, 0.0) * e for c, e in moves_now.items()))
    hand_score /= target.sensitivity.swing.h5
    row = next(k for k in spec.selection.kept if k.target_id == OIL_ROW)
    before = next(k for k in plain.selection.kept if k.target_id == OIL_ROW)
    assert math.isclose(row.channel_score, hand_score, rel_tol=1e-12)
    assert not math.isclose(row.channel_score, before.channel_score)


@pytest.mark.parametrize(
    ("scope", "groups", "stocks"),
    [(Scope.STANDARD, 10, 15), (Scope.BROAD, 19, 21)],
)
def test_budgets_follow_the_scope_with_ring_zero_always_in(
    scope: Scope, groups: int, stocks: int
) -> None:
    catalogue, tables = widened()
    assembly = assemble(event_with(scope_hint=scope), catalogue, tables=tables)
    for spec in assembly.specs:
        assert by_ring(spec) == {Ring.MARKET: 5, Ring.GROUPS: groups, Ring.STOCKS: stocks}
        reasons = kept(spec)
        ring_zero = [t.target_id for t in spec.targets if t.row.ring is Ring.MARKET]
        assert all(reasons[t] is SelectionReason.MARKET_RING for t in ring_zero)
        assert spec.selection.considered == len(catalogue.rows)
        assert spec.selection.budget_shared == 0
        shown = min(LEFT_OUT_SHOWN, len(catalogue.rows) - len(reasons))
        assert len(spec.selection.left_out) == shown
    if scope is Scope.STANDARD:
        reasons = kept(assembly.specs[0])
        copies = sorted(t for t in reasons if t.startswith("stk_copy_"))
        assert copies == [f"stk_copy_{i:02d}" for i in range(len(copies))]
        assert len(copies) < EXTRA_STOCKS
        assert COPIED not in reasons


def test_contained_keeps_the_top_ten_groups_and_stocks_together() -> None:
    catalogue, tables = widened()
    heavy = record_heavy(tables, len(fake_library().events))
    assembly = assemble(event_with(scope_hint=Scope.CONTAINED), catalogue, tables=heavy)
    rank = ranks(assembly)
    for spec in assembly.specs:
        rings = by_ring(spec)
        assert rings[Ring.MARKET] == 5
        assert rings[Ring.GROUPS] + rings[Ring.STOCKS] == 10
        report = spec.selection
        assert (report.budget_groups, report.budget_stocks, report.budget_shared) == (0, 0, 10)
        scored = [k.target_id for k in report.kept if k.reason is SelectionReason.SCORE]
        assert len(scored) == 10
        out = [r.target_id for r in report.left_out]
        assert min(rank[t] for t in scored) >= max(rank[t] for t in out)
        assert kept(spec)[RECORD_HEAVY] is SelectionReason.SCORE
        beaten = [t for t in out if catalogue.row(t).ring is Ring.GROUPS]
        assert beaten
        assert all(rank[t] < rank[RECORD_HEAVY] for t in beaten)


def test_named_and_fact_stocks_are_kept_below_the_cut() -> None:
    catalogue, tables = widened()
    event = event_with(scope_hint=Scope.CONTAINED, named_targets=["sec_tech", "stk_aegis_systems"])
    facts = [
        ExposureFactRef(target_id="stk_copy_15", reason="input_cost"),
        ExposureFactRef(target_id="yd_wheat", reason="sanctions_listed"),
    ]
    assembly = assemble(event, catalogue, tables=tables, exposure_facts=facts)
    for spec in assembly.specs:
        reasons = kept(spec)
        assert reasons["sec_tech"] is SelectionReason.NAMED
        assert reasons["stk_aegis_systems"] is SelectionReason.NAMED
        assert reasons["stk_copy_15"] is SelectionReason.RESEARCH_FACT
        assert reasons.get("yd_wheat") in (None, SelectionReason.SCORE)
        assert list(reasons.values()).count(SelectionReason.SCORE) == 10
        assert len(reasons) == 5 + 2 + 10 + 1
    with pytest.raises(InvalidSpecError, match="not in the catalogue"):
        assemble(event_with(named_targets=["stk_nowhere"]))


def test_a_record_heavy_name_enters_on_its_record_score() -> None:
    catalogue, tables = widened()

    def yours(n_events: int) -> WorldSpec:
        heavy = record_heavy(tables, n_events)
        return assemble(event_with(), catalogue, tables=heavy).specs[2]

    spec = yours(len(fake_library().events))
    assert spec.version.version_id == "yours"
    row = next(k for k in spec.selection.kept if k.target_id == RECORD_HEAVY)
    assert row.reason is SelectionReason.SCORE
    assert row.channel_score == 0.0
    assert row.record_weight > 0.0
    assert math.isclose(row.record_score, 3.0)
    assert RECORD_HEAVY not in kept(yours(2))


def test_analogues_need_their_whole_window_on_the_trading_calendar_before_the_as_of() -> None:
    def at(as_of: date) -> WorldAssembly:
        return assemble(event_with(as_of=as_of))

    early = date(2024, 9, 17)
    assert any(m.event_id == JADE for m in fixture_tables(fake_library(), early).channel_moves)
    before = at(early)
    assert JADE not in before.analogue_ids
    assert all(JADE not in s.model_dump_json() for s in before.specs)
    assert JADE in at(date(2024, 9, 18)).analogue_ids


def test_the_replay_reads_strictly_before_the_event_with_tables_from_the_day_before() -> None:
    library = fake_library()
    assembly = assemble(
        event_with(as_of=BEFORE_GRANITE),
        tables=fixture_tables(library, BEFORE_GRANITE),
        strictly_before=GRANITE_START,
    )
    assert assembly.analogue_ids == EARLIER_FOUR
    for spec in assembly.specs:
        assert all(t.sensitivity.window_end <= BEFORE_GRANITE for t in spec.targets)


def test_leaving_one_event_out_equals_deleting_it_from_the_library() -> None:
    library = fake_library()
    left_out = assemble(library=library, exclude_event=JADE)
    deleted = library.model_copy(
        update={"events": [e for e in library.events if e.event_id != JADE]}
    )
    assert left_out == assemble(library=deleted)
    assert left_out != assemble(library=library)
    for spec in left_out.specs:
        assert JADE not in spec.model_dump_json()
    stale = fixture_tables(library, STALE_DAY)
    assert assemble(library=library, tables=stale, exclude_event=JADE).specs


def refused_cases() -> list[tuple[Callable[[], WorldAssembly], str]]:
    library = fake_library()
    tables = fixture_tables(library)
    other_copy = library.model_copy(update={"events": library.events[:-1]})
    return [
        (lambda: assemble(event_with(as_of=date(2026, 12, 3)), tables=tables), "after the event"),
        (
            lambda: assemble(tables=tables.model_copy(update={"catalogue_version": "other"})),
            "another catalogue",
        ),
        (
            lambda: assemble(
                library=library.model_copy(update={"library_version": "other"}), tables=tables
            ),
            "another event library",
        ),
        (lambda: assemble(library=other_copy, tables=tables), "another copy"),
        (lambda: assemble(judgements={"nope": []}), "versions the event lacks"),
        (lambda: assemble(strictly_before=FAKE_AS_OF), "before the strictly-before"),
        (lambda: assemble(strictly_before=GRANITE_START), "before the strictly-before"),
        (lambda: assemble(tables=fixture_tables(library, STALE_DAY)), "more than a week"),
        (lambda: assemble(exclude_event="no_such_event"), "lacks"),
    ]


@pytest.mark.parametrize(("call", "message"), refused_cases())
def test_mismatched_or_leaky_inputs_are_refused(
    call: Callable[[], WorldAssembly], message: str
) -> None:
    with pytest.raises(InvalidSpecError, match=message) as refused:
        call()
    assert not isinstance(refused.value, NoAnalogueError)


def test_no_analogue_left_is_its_own_decline() -> None:
    library = fake_library()
    alone = library.model_copy(update={"events": library.events[:1]})
    with pytest.raises(NoAnalogueError, match="no analogue"):
        assemble(
            library=alone, tables=fixture_tables(alone), exclude_event=alone.events[0].event_id
        )


def test_targets_without_prices_or_sensitivity_are_left_out_and_reported() -> None:
    tables = fixture_tables(fake_library())
    changed = revalidated(
        tables,
        sensitivities=[s for s in tables.sensitivities if s.target_id != COPIED],
        without_prices=["idx_vix"],
    )
    assembly = assemble(event_with(), tables=changed)
    assert assembly.without_data == ("idx_vix", COPIED)
    for spec in assembly.specs:
        assert not {"idx_vix", COPIED} & set(kept(spec))
    with pytest.raises(InvalidSpecError, match="named targets without"):
        assemble(event_with(named_targets=[COPIED]), tables=changed)
