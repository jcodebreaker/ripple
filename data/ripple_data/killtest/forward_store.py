import fcntl
import hashlib
import json
import math
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ripple_data.errors import DataError
from ripple_data.killtest.models import Fit

FORWARD_FILE = "kill_test_forward.json"
FORWARD_VERSION = "7.4 v2.1"
FROZEN_HEADER = "8d1230820101dbb5d116a1d65f9acc4b4a75afc3a3c1f552c5af8d11e6cd3485"

type Json = dict[str, object]


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _floats(body: object) -> dict[str, float]:
    if not isinstance(body, dict):
        return {}
    return {str(k): float(v) if v is not None else math.nan for k, v in body.items()}


def _ints(body: object) -> dict[str, int]:
    return {k: int(v) for k, v in _floats(body).items()}


def _float(value: object) -> float:
    return float(value) if isinstance(value, int | float) else math.nan


def fit_json(fit: Fit) -> Json:
    return {
        "kappa": fit.kappa,
        "kappa_raw": fit.kappa_raw,
        "kappa_se": {k: _finite(v) for k, v in fit.kappa_se.items()},
        "kappa_n": fit.kappa_n,
        "phi": fit.phi,
        "phi_se": {k: _finite(v) for k, v in fit.phi_se.items()},
        "phi_n": fit.phi_n,
        "phi_pooled": _finite(fit.phi_pooled),
        "phi_pooled_se": _finite(fit.phi_pooled_se),
        "n_days": fit.n_days,
    }


def fit_from_json(body: object) -> Fit:
    found = body if isinstance(body, dict) else {}
    return Fit(
        kappa=_floats(found.get("kappa")),
        kappa_se=_floats(found.get("kappa_se")),
        kappa_n=_ints(found.get("kappa_n")),
        phi=_floats(found.get("phi")),
        phi_se=_floats(found.get("phi_se")),
        phi_n=_ints(found.get("phi_n")),
        phi_pooled=_float(found.get("phi_pooled")),
        phi_pooled_se=_float(found.get("phi_pooled_se")),
        n_days=int(_float(found.get("n_days"))),
        kappa_raw=_floats(found.get("kappa_raw")),
    )


def header_digest(store: Json) -> str:
    header = {k: v for k, v in store.items() if k != "days"}
    text = json.dumps(header, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_store(path: Path, header: str = FROZEN_HEADER) -> Json | None:
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError as error:
        raise DataError(f"{path} is not valid JSON; the forward store is never rebuilt") from error
    if not isinstance(loaded, dict) or loaded.get("version") != FORWARD_VERSION:
        raise DataError(f"{path} is not a version {FORWARD_VERSION} forward store")
    found = header_digest(loaded)
    if found != header:
        raise DataError(f"{path} has frozen header {found}, not the pinned {header}")
    return loaded


def _sync_dir(directory: Path) -> None:
    handle = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def save_store(path: Path, body: Json) -> None:
    write_atomic(path, json.dumps(body, indent=1) + "\n")


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    _sync_dir(path.parent)


@contextmanager
def store_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def stored_rows(store: Json) -> list[Json]:
    rows = store.get("days")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
