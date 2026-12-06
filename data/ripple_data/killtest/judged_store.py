import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import structlog
from pydantic import ValidationError

from ripple_contracts.judgement import FreezeManifest, JudgeManifest, manifest_hash
from ripple_data.errors import DataError
from ripple_data.killtest.forward_store import (
    FORWARD_FILE,
    FORWARD_VERSION,
    FROZEN_HEADER,
    Json,
    header_digest,
    load_store,
    store_lock,
    stored_rows,
    write_atomic,
)
from ripple_data.killtest.judged_verdict import judged_rules

log = structlog.get_logger("ripple_data.killtest.judged")

JUDGED_FILE = "kill_test_forward_judged.json"
MANIFEST_FILE = "judge_manifest.json"
CANDIDATE_FILE = "judge_manifest_candidate.json"
SEALS_DIR = "forward_judgements"
JUDGED_VERSION = "7.4 J1"
CANDIDATE_REGISTRATION = "7.4 J1 candidate"
JUDGED_HEADER: str | None = None
NEW_YORK = ZoneInfo("America/New_York")
FORMS = ("8-K", "6-K", "10-Q", "10-K", "20-F")
MAX_DOC_CHARS = 12_000
MAX_DOCS = 3
MAX_EVIDENCE_PER_LINK = 3
JUDGE_SEED = 20261206


def registration(judge: JudgeManifest, registered_at: datetime, candidate: bool) -> FreezeManifest:
    return FreezeManifest(
        registration=CANDIDATE_REGISTRATION if candidate else JUDGED_VERSION,
        registered_at=registered_at,
        judge=judge,
        forms=list(FORMS),
        max_doc_chars=MAX_DOC_CHARS,
        max_docs=MAX_DOCS,
        max_evidence_per_link=MAX_EVIDENCE_PER_LINK,
        seed=JUDGE_SEED,
    )


def load_manifest(path: Path) -> FreezeManifest | None:
    if not path.is_file():
        return None
    try:
        return FreezeManifest.model_validate_json(path.read_text("utf-8"))
    except ValidationError as error:
        raise DataError(f"{path} is not a judge freeze manifest") from error


def final_manifest(report_dir: Path) -> FreezeManifest | None:
    found = load_manifest(report_dir / MANIFEST_FILE)
    if found is not None and found.registration != JUDGED_VERSION:
        raise DataError(
            f"{report_dir / MANIFEST_FILE} registers {found.registration!r}, not {JUDGED_VERSION!r}"
        )
    return found


def first_day(freeze: FreezeManifest) -> date:
    return freeze.registered_at.astimezone(NEW_YORK).date()


def render_store(body: Json) -> str:
    header = {k: v for k, v in body.items() if k != "days"}
    text = json.dumps(header, indent=1)
    rows = [json.dumps(r, separators=(",", ":")) for r in stored_rows(body)]
    days = '"days": [\n' + ",\n".join(rows) + ("\n" if rows else "") + "]"
    return text[:-2] + ",\n " + days + "\n}\n" if header else "{\n " + days + "\n}\n"


def save_judged(path: Path, body: Json) -> None:
    write_atomic(path, render_store(body))


def create_judged(report_dir: Path, freeze: FreezeManifest) -> Json:
    forward_path = report_dir / FORWARD_FILE
    if load_store(forward_path, FROZEN_HEADER) is None:
        raise DataError(f"{forward_path} is missing; arm J reads the v2.1 frozen fit")
    return {
        "version": JUDGED_VERSION,
        "registered_at": freeze.registered_at.isoformat(),
        "created_at": datetime.now(UTC).isoformat(),
        "manifest_sha256": manifest_hash(freeze),
        "first_day_after": first_day(freeze).isoformat(),
        "reads": {
            "version": FORWARD_VERSION,
            "file": FORWARD_FILE,
            "header_sha256": FROZEN_HEADER,
            "file_sha1": hashlib.sha1(forward_path.read_bytes(), usedforsecurity=False).hexdigest(),
        },
        "rules": judged_rules(),
        "days": [],
    }


def freeze_candidate(report_dir: Path, judge: JudgeManifest, now: datetime) -> Path:
    if (report_dir / MANIFEST_FILE).exists():
        raise DataError("the final judge manifest exists; a candidate is no longer frozen")
    path = report_dir / CANDIDATE_FILE
    write_atomic(path, registration(judge, now, True).model_dump_json(indent=1) + "\n")
    return path


def freeze_judged(report_dir: Path, judge: JudgeManifest, now: datetime) -> str:
    path, manifest_path = report_dir / JUDGED_FILE, report_dir / MANIFEST_FILE
    with store_lock(path):
        if path.exists() or manifest_path.exists():
            raise DataError(f"{manifest_path} exists; arm J is registered once and never again")
        freeze = registration(judge, now, False)
        store = create_judged(report_dir, freeze)
        write_atomic(manifest_path, freeze.model_dump_json(indent=1) + "\n")
        save_judged(path, store)
    digest = header_digest(store)
    log.warning("judged_store_frozen", path=str(path), header_sha256=digest)
    return digest


def load_judged(path: Path, freeze: FreezeManifest, header: str | None) -> Json | None:
    if not path.is_file():
        if header is not None:
            raise DataError(f"{path} is missing; the pinned arm J store is never recreated")
        return None
    try:
        loaded = json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError as error:
        raise DataError(f"{path} is not valid JSON; the arm J store is never rebuilt") from error
    if not isinstance(loaded, dict) or loaded.get("version") != JUDGED_VERSION:
        raise DataError(f"{path} is not a version {JUDGED_VERSION} store")
    found = header_digest(loaded)
    if header is not None and found != header:
        raise DataError(f"{path} has frozen header {found}, not the pinned {header}")
    reads = loaded.get("reads")
    if not isinstance(reads, dict) or reads.get("header_sha256") != FROZEN_HEADER:
        raise DataError(f"{path} does not read the pinned v2.1 forward store")
    if loaded.get("rules") != judged_rules():
        raise DataError(f"{path} registers rules that differ from the code's arm J rules")
    if loaded.get("manifest_sha256") != manifest_hash(freeze):
        raise DataError(f"{path} was registered with another judge manifest")
    return loaded
