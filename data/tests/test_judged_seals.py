import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from ripple_contracts.judgement import FreezeManifest, SealedJudgement, seal_judgement
from ripple_data.killtest.judged_seals import (
    FORKED,
    MISNAMED,
    NOT_ON_CHAIN,
    REPEATED,
    UNREADABLE,
    chain_seals,
    load_seals,
)
from ripple_data.killtest.judged_store import registration
from ripple_testing.data_judged import (
    HUB,
    SEALED_AT,
    hub_day_pack,
    judged_set,
    seal_all,
    true_readings,
    world_edges,
    write_seals,
)
from ripple_testing.fake_judgement import FAKE_MANIFEST

REGISTERED = datetime(2026, 12, 20, tzinfo=UTC)
FINAL = registration(FAKE_MANIFEST, REGISTERED, False)
CANDIDATE = registration(FAKE_MANIFEST, REGISTERED - timedelta(days=3), True)
DAYS = [date(2027, 1, 4) + timedelta(days=k) for k in range(3)]
ANOTHER_FREEZE = "was sealed under another freeze manifest"


def _sealed(days: list[date], freeze: FreezeManifest = FINAL) -> list[SealedJudgement]:
    edges = world_edges()
    packs = [hub_day_pack(HUB, d, edges) for d in days]
    return seal_all([(p, judged_set(p, true_readings(edges))) for p in packs], freeze)


def _after(record: SealedJudgement, prev: SealedJudgement) -> SealedJudgement:
    pack = record.pack
    return seal_judgement(
        pack, record.judgement_set, record.freeze, SEALED_AT, SEALED_AT, prev.seal_hash
    )


def test_a_fork_breaks_both_branches() -> None:
    first, second = _sealed(DAYS[:2])
    rival = _after(_sealed([DAYS[2]])[0], first)
    seals = chain_seals([first, second, rival], [FINAL])
    assert list(seals.valid) == [(HUB, DAYS[0])]
    assert seals.broken == {(HUB, DAYS[1]): FORKED, (HUB, DAYS[2]): FORKED}


def test_a_repeated_hub_day_breaks_the_day() -> None:
    first = _sealed([DAYS[0]])[0]
    again = _after(_sealed([DAYS[0]])[0], first)
    later = _after(_sealed([DAYS[1]])[0], again)
    seals = chain_seals([first, again, later], [FINAL])
    assert seals.valid == {}
    assert seals.broken == {(HUB, DAYS[0]): REPEATED, (HUB, DAYS[1]): NOT_ON_CHAIN}


def test_another_freeze_and_a_candidate_seal_are_refused(tmp_path: Path) -> None:
    other = registration(FAKE_MANIFEST, REGISTERED + timedelta(days=1), False)
    seals = chain_seals(_sealed(DAYS[:2], other), [FINAL])
    assert seals.broken == {(HUB, DAYS[0]): ANOTHER_FREEZE, (HUB, DAYS[1]): NOT_ON_CHAIN}
    write_seals(tmp_path, _sealed(DAYS[:1], CANDIDATE))
    assert load_seals(tmp_path, [FINAL]).broken == {(HUB, DAYS[0]): ANOTHER_FREEZE}
    assert list(load_seals(tmp_path, [FINAL, CANDIDATE]).valid) == [(HUB, DAYS[0])]


def test_unreadable_and_misnamed_files_break_their_own_days(tmp_path: Path) -> None:
    first, second, third = _sealed(DAYS)
    write_seals(tmp_path, [first])
    broken = {**third.model_dump(mode="json"), "seal_hash": None}
    (tmp_path / "copy.json").write_text(json.dumps(broken), "utf-8")
    (tmp_path / f"{DAYS[2] + timedelta(days=1)}_{HUB}.json").write_text("{", "utf-8")
    (tmp_path / f"{DAYS[0] + timedelta(days=9)}_{HUB}.json").write_text(
        second.model_dump_json(), "utf-8"
    )
    seals = load_seals(tmp_path, [FINAL])
    assert list(seals.valid) == [(HUB, DAYS[0])]
    assert seals.broken == {
        (HUB, DAYS[1]): MISNAMED,
        (HUB, DAYS[2]): UNREADABLE,
        (HUB, DAYS[2] + timedelta(days=1)): UNREADABLE,
    }
    assert sorted(seals.unreadable) == [f"{DAYS[2] + timedelta(days=1)}_{HUB}.json", "copy.json"]
