import re
import secrets

SPEC_VERSION = re.compile(r":s([0-9]{1,9})")
DIGITS = re.compile(r"[0-9]{1,18}")
MAX_SEQ = 2**63 - 1


def new_run_id() -> str:
    return "run_" + secrets.token_hex(6)


def spec_version_of(spec_id: str) -> int | None:
    _, sep, tail = spec_id.rpartition(":s")
    match = SPEC_VERSION.fullmatch(sep + tail) if sep else None
    return int(match.group(1)) if match else None


def parse_count(raw: str | None) -> int | None:
    if raw is None:
        return None
    if not DIGITS.fullmatch(raw):
        return None
    value = int(raw)
    return value if value <= MAX_SEQ else None
