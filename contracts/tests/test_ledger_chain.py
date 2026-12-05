from datetime import UTC, datetime

from ripple_contracts.enums import ResearchMode
from ripple_contracts.models import LedgerEntry
from ripple_contracts.testing.ledger_chain import GENESIS_HASH, chain_entry, chain_is_valid


def _entry(question: str) -> LedgerEntry:
    return LedgerEntry(
        ledger_id="",
        seq=0,
        created_at=datetime(2026, 12, 4, tzinfo=UTC),
        run_id="run_a",
        snapshot_id="run_a:v3",
        question=question,
        pipeline_version="p1.0.0",
        engine_version="0.0.0-fake",
        model_ids={},
        model_cutoffs={},
        research_mode=ResearchMode.OFFLINE,
        spec_hash="h",
        seed=1,
        nodes=[],
        branch_probs={},
        resolution_rule="r",
        prev_hash="",
        entry_hash="",
    )


def _chain() -> list[LedgerEntry]:
    first = chain_entry(_entry("one"), 1, GENESIS_HASH)
    return [first, chain_entry(_entry("two"), 2, first.entry_hash)]


def test_valid_chain() -> None:
    assert chain_is_valid(_chain())
    assert chain_is_valid([])


def test_tampered_content_is_detected() -> None:
    first, second = _chain()
    assert not chain_is_valid([first, second.model_copy(update={"question": "edited"})])


def test_broken_links_and_ids_are_detected() -> None:
    first, second = _chain()
    assert not chain_is_valid([second])
    assert not chain_is_valid([first, second.model_copy(update={"prev_hash": GENESIS_HASH})])
    assert not chain_is_valid([first.model_copy(update={"ledger_id": "led_x"}), second])
