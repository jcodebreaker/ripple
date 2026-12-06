import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Protocol

import structlog

from ripple_contracts.enums import VerifierResult
from ripple_contracts.evidence import find_span
from ripple_contracts.models import Edge, Evidence
from ripple_data.errors import DataError
from ripple_data.killtest.amendment import (
    AMENDMENT_VERSION,
    REGISTERED_ON,
    amendment_block,
    rules_json,
    scored_rows,
)
from ripple_data.killtest.forward_store import (
    FORWARD_FILE,
    FORWARD_VERSION,
    FROZEN_HEADER,
    Json,
    header_digest,
    load_store,
    save_store,
    store_lock,
    stored_rows,
)

log = structlog.get_logger("ripple_data.killtest.amendment")

AMENDMENT_FILE = "kill_test_forward_v2_2.json"
AMENDMENT_HEADER = "70bdd2ec705ca071647b139f2e4fd0819e72840e4d52a2ae028642f0d374bb9c"
VERIFIED = frozenset({VerifierResult.EXACT, VerifierResult.PARTIAL})
NOT_REGISTERED = "not registered: the v2.2 file is missing"

type Recorder = Callable[[Json], Json]
type Quantiles = Callable[[Json], Json]


class EvidenceSource(Protocol):
    def evidence(self, evidence_ids: list[str]) -> list[Evidence]: ...

    def document_text(self, doc_id: str) -> str: ...


class QuoteChecker:
    def __init__(self, source: EvidenceSource) -> None:
        self._source = source
        self._texts: dict[str, str] = {}
        self._found: dict[tuple[str, str], bool] = {}

    def _quote_found(self, doc_id: str, quote: str) -> bool:
        key = (doc_id, quote)
        if key not in self._found:
            if doc_id not in self._texts:
                self._texts[doc_id] = self._source.document_text(doc_id)
            self._found[key] = find_span(self._texts[doc_id], quote) is not None
        return self._found[key]

    def backed(self, edge: Edge) -> bool:
        return any(
            item.claim.verifier_result in VERIFIED
            and self._quote_found(item.claim.doc_id, item.claim.quote)
            for item in self._source.evidence(edge.evidence_ids)
        )

    def row(self, hub: str, day: date, edges: list[Edge]) -> Json:
        unbacked = sorted(e.edge_id for e in edges if not self.backed(e))
        return {
            "hub": hub,
            "date": day.isoformat(),
            "links_shown": len(edges),
            "links_quote_backed": len(edges) - len(unbacked),
            "unbacked": unbacked,
        }


def checked_quantiles(forward: Json, found: Json) -> Json:
    if found.get("q80") != forward.get("range_quantiles"):
        raise DataError("recomputed 10th and 90th percentiles differ from the frozen v2.1 ones")
    if found.get("past_name_days") != forward.get("range_past_name_days"):
        raise DataError("recomputed past supplier name-days differ from the frozen v2.1 count")
    return found


def create_amendment(forward_path: Path, quantiles: Quantiles) -> Json:
    forward = load_store(forward_path, FROZEN_HEADER)
    if forward is None:
        raise DataError(f"{forward_path} is missing; v2.2 amends a frozen v2.1 forward store")
    if stored_rows(forward):
        raise DataError("v2.2 is registered only before the first forward day is scored")
    return {
        "version": AMENDMENT_VERSION,
        "registered_on": REGISTERED_ON,
        "created_at": datetime.now(UTC).isoformat(),
        "amends": {
            "version": FORWARD_VERSION,
            "file": FORWARD_FILE,
            "header_sha256": FROZEN_HEADER,
            "file_sha1": hashlib.sha1(forward_path.read_bytes(), usedforsecurity=False).hexdigest(),
            "scored_days_at_registration": 0,
        },
        "rules": rules_json(),
        "range_quantiles": checked_quantiles(forward, quantiles(forward)),
        "days": [],
    }


def freeze_amendment(report_dir: Path, quantiles: Quantiles) -> str:
    path = report_dir / AMENDMENT_FILE
    forward_path = report_dir / FORWARD_FILE
    with store_lock(path):
        if path.exists():
            raise DataError(f"{path} exists; v2.2 is registered once and never recreated")
        with store_lock(forward_path):
            store = create_amendment(forward_path, quantiles)
            save_store(path, store)
    digest = header_digest(store)
    log.warning("forward_amendment_frozen", path=str(path), header_sha256=digest)
    return digest


def load_amendment(path: Path, header: str = AMENDMENT_HEADER) -> Json | None:
    if not path.is_file():
        return None
    store = load_store_as(path, AMENDMENT_VERSION)
    found = header_digest(store)
    if found != header:
        raise DataError(f"{path} has frozen header {found}, not the pinned {header}")
    amends = store.get("amends")
    if not isinstance(amends, dict) or amends.get("header_sha256") != FROZEN_HEADER:
        raise DataError(f"{path} does not amend the pinned v2.1 forward store")
    if store.get("rules") != rules_json():
        raise DataError(f"{path} registers rules that differ from the code's v2.2 rules")
    return store


def load_store_as(path: Path, version: str) -> Json:
    try:
        loaded = json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError as error:
        raise DataError(f"{path} is not valid JSON; the v2.2 file is never rebuilt") from error
    if not isinstance(loaded, dict) or loaded.get("version") != version:
        raise DataError(f"{path} is not a version {version} registration")
    return loaded


def _record(store: Json, rows: list[Json], record: Recorder) -> int:
    links = stored_rows(store)
    done = {str(r.get("date")) for r in links}
    stamp = datetime.now(UTC).isoformat()
    fresh = [
        {**record(r), "recorded_at": stamp}
        for r in scored_rows(rows)
        if str(r.get("date")) not in done
    ]
    store["days"] = sorted([*links, *fresh], key=lambda r: str(r.get("date")))
    return len(fresh)


def _quantiles(store: Json) -> Json:
    found = store.get("range_quantiles")
    return found if isinstance(found, dict) else {}


def run_amendment(
    report_dir: Path,
    recorder: Callable[[Json], Recorder],
    forward_header: str = FROZEN_HEADER,
    header: str = AMENDMENT_HEADER,
) -> Json:
    path = report_dir / AMENDMENT_FILE
    with store_lock(path):
        store = load_amendment(path, header)
        forward = load_store(report_dir / FORWARD_FILE, forward_header)
        rows = stored_rows(forward) if forward is not None else []
        if store is None and forward is not None and forward_header == FROZEN_HEADER:
            raise DataError(f"{path} is missing; the pinned v2.2 registration is never recreated")
        if store is None or forward is None:
            return amendment_block(rows, [], {}, {"status": NOT_REGISTERED})
        added = _record(store, rows, recorder(forward))
        if added:
            save_store(path, store)
            log.info("forward_amendment_days_recorded", added=added)
    extra = {"amends": store.get("amends"), "store_created_at": store.get("created_at")}
    return amendment_block(rows, stored_rows(store), _quantiles(store), extra)
