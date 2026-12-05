import hashlib

from ripple_contracts.hashing import canonical_json
from ripple_contracts.models import LedgerEntry

GENESIS_HASH = "0" * 64
HASH_EXCLUDED_FIELDS = frozenset({"entry_hash", "ledger_id"})


def entry_hash(entry: LedgerEntry) -> str:
    payload = entry.prev_hash + canonical_json(entry, HASH_EXCLUDED_FIELDS)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def chain_entry(entry: LedgerEntry, seq: int, prev_hash: str) -> LedgerEntry:
    staged = entry.model_copy(update={"seq": seq, "prev_hash": prev_hash})
    digest = entry_hash(staged)
    return staged.model_copy(update={"entry_hash": digest, "ledger_id": "led_" + digest[:12]})


def chain_is_valid(entries: list[LedgerEntry]) -> bool:
    prev_hash = GENESIS_HASH
    for seq, entry in enumerate(entries, start=1):
        if entry.seq != seq or entry.prev_hash != prev_hash:
            return False
        if (
            entry.entry_hash != entry_hash(entry)
            or entry.ledger_id != "led_" + entry.entry_hash[:12]
        ):
            return False
        prev_hash = entry.entry_hash
    return True
