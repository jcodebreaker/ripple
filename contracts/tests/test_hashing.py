import hashlib
import math

import pytest

from ripple_contracts.enums import DistKind
from ripple_contracts.hashing import canonical_json, content_hash
from ripple_contracts.models import Dist, Driver


def test_canonical_json_sorts_keys_without_whitespace() -> None:
    dist = Dist(kind=DistKind.NORMAL, params={"sigma": 0.1, "mu": 0.5})
    assert canonical_json(dist) == '{"kind":"normal","params":{"mu":0.5,"sigma":0.1}}'


def test_canonical_json_writes_floats_by_repr() -> None:
    dist = Dist(kind=DistKind.POINT, params={"value": 0.1 + 0.2})
    assert repr(0.1 + 0.2) in canonical_json(dist)


def test_canonical_json_can_exclude_fields() -> None:
    driver = Driver(slot_id=None, label="x", share=0.5)
    assert canonical_json(driver, {"label", "evidence_ids"}) == '{"share":0.5,"slot_id":null}'


def test_canonical_json_rejects_nan() -> None:
    with pytest.raises(ValueError, match="JSON compliant"):
        canonical_json(Dist(kind=DistKind.POINT, params={"value": math.nan}))


def test_content_hash_is_sha256_of_canonical_json_without_excluded_fields() -> None:
    a = Driver(slot_id="s", label="first", share=0.5)
    b = Driver(slot_id="s", label="second", share=0.5)
    expected = hashlib.sha256(canonical_json(a, {"label"}).encode()).hexdigest()
    assert content_hash(a, {"label"}) == expected
    assert content_hash(a, {"label"}) == content_hash(b, {"label"})
    assert content_hash(a, set()) != content_hash(b, set())
