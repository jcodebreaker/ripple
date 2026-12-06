import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import structlog

from ripple_contracts.world import Catalogue, EventLibrary
from ripple_data.errors import DataError
from ripple_data.killtest.forward_store import store_lock
from ripple_data.world.files import write_atomic
from ripple_data.world.tables import library_sha256
from ripple_data.worldreplay.registration import (
    PRIOR_EVENTS,
    RECORD_RULE,
    REGISTRATION,
    REGISTRATION_SHA256,
    REGISTRY_SHA256,
    REGISTRY_VERSION,
    registration_rules,
    registration_sha256,
)
from ripple_engine import SHIPPED_WORLD_REGISTRY

log = structlog.get_logger("ripple_data.worldreplay.freeze")

REGISTRATION_FILE = "world_replay_registration.json"
REPORT_PREFIX = "world_replay_"
OWNER_GO_AHEAD = (
    "the 7.5 R-1 freeze waits for the owner's explicit go-ahead; "
    "rerun with --i-have-owner-approval once the owner has given it"
)

type Json = dict[str, object]


class OwnerApprovalRequiredError(DataError):
    pass


@dataclass(frozen=True)
class Frozen:
    path: Path
    registered_at: str
    library_version: str
    library_sha256: str
    catalogue_version: str
    catalogue_sha256: str


def catalogue_sha256(catalogue: Catalogue) -> str:
    return hashlib.sha256(catalogue.model_dump_json().encode("utf-8")).hexdigest()


def file_sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes(), usedforsecurity=False).hexdigest()


def code_problems() -> list[str]:
    problems = []
    if registration_sha256() != REGISTRATION_SHA256:
        problems.append("the registration text differs from the pinned 7.5 R-1 text")
    registry = SHIPPED_WORLD_REGISTRY
    if (registry.registry_version, registry.sha256) != (REGISTRY_VERSION, REGISTRY_SHA256):
        problems.append("the world registry is not the one registered for 7.5 R-1")
    if registry.record_rule != RECORD_RULE or registry.prior_events != PRIOR_EVENTS:
        problems.append("the record rule or prior events differ from the registered ones")
    return problems


def scored_reports(report_dir: Path) -> list[str]:
    return sorted(
        p.name
        for p in report_dir.glob(f"{REPORT_PREFIX}*")
        if p.name != REGISTRATION_FILE and not p.name.endswith(".lock")
    )


def registration_body(catalogue: Catalogue, library: EventLibrary, now: datetime) -> Json:
    return {
        "version": REGISTRATION,
        "registered_at": now.isoformat(),
        "rules": registration_rules(),
        "rules_sha256": REGISTRATION_SHA256,
        "library_version": library.library_version,
        "library_sha256": library_sha256(library),
        "catalogue_version": catalogue.catalogue_version,
        "catalogue_sha256": catalogue_sha256(catalogue),
        "scored_reports_at_registration": 0,
    }


def freeze_registration(
    report_dir: Path,
    catalogue: Catalogue,
    library: EventLibrary,
    now: datetime,
    owner_approved: bool,
) -> Path:
    if not owner_approved:
        raise OwnerApprovalRequiredError(OWNER_GO_AHEAD)
    problems = code_problems()
    if problems:
        raise DataError("; ".join(problems))
    path = report_dir / REGISTRATION_FILE
    with store_lock(path):
        if path.exists():
            raise DataError(f"{path} exists; 7.5 R-1 is registered once and never recreated")
        scored = scored_reports(report_dir)
        if scored:
            raise DataError(f"world replay reports exist before the registration: {scored}")
        body = registration_body(catalogue, library, now)
        write_atomic(path, json.dumps(body, indent=1, sort_keys=True) + "\n")
    log.warning("world_replay_registered", path=str(path), sha1=file_sha1(path))
    return path


def _text(body: Json, key: str) -> str:
    value = body.get(key)
    if not isinstance(value, str):
        raise DataError(f"the registration has no {key}")
    return value


def load_registration(path: Path, catalogue: Catalogue, library: EventLibrary) -> Frozen:
    if not path.is_file():
        raise DataError(f"{path} is missing: 7.5 R-1 is frozen before any score")
    try:
        body = json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError as error:
        raise DataError(f"{path} is not valid JSON") from error
    if not isinstance(body, dict) or body.get("version") != REGISTRATION:
        raise DataError(f"{path} is not a {REGISTRATION} registration")
    problems = code_problems()
    if body.get("rules") != registration_rules() or body.get("rules_sha256") != REGISTRATION_SHA256:
        problems.append("the frozen rules differ from the code's 7.5 R-1 rules")
    if body.get("library_sha256") != library_sha256(library):
        problems.append("the event library changed since the registration")
    if body.get("catalogue_sha256") != catalogue_sha256(catalogue):
        problems.append("the catalogue changed since the registration")
    if problems:
        raise DataError(f"{path}: {'; '.join(problems)}")
    return Frozen(
        path=path,
        registered_at=_text(body, "registered_at"),
        library_version=_text(body, "library_version"),
        library_sha256=_text(body, "library_sha256"),
        catalogue_version=_text(body, "catalogue_version"),
        catalogue_sha256=_text(body, "catalogue_sha256"),
    )
