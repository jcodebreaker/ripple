import hashlib
import math

import pytest

from ripple_contracts.dists import Normal, NormalParams, Point, PointParams
from ripple_contracts.enums import DistKind
from ripple_contracts.hashing import (
    canonical_json,
    claim_id,
    content_hash,
    shock_content_id,
    spec_input_hash,
)
from ripple_contracts.models import Driver
from ripple_contracts.refs import PRICED_IN
from ripple_testing.factories import make_shock, make_spec


def test_canonical_json_sorts_keys_without_whitespace() -> None:
    dist = Normal(kind=DistKind.NORMAL, params=NormalParams(sigma=0.1, mu=0.5))
    assert canonical_json(dist) == '{"kind":"normal","params":{"mu":0.5,"sigma":0.1}}'


def test_canonical_json_writes_floats_by_repr() -> None:
    dist = Point(kind=DistKind.POINT, params=PointParams(value=0.1 + 0.2))
    assert repr(0.1 + 0.2) in canonical_json(dist)


def test_canonical_json_can_exclude_fields() -> None:
    driver = Driver(slot_id=None, label="x", share=0.5)
    assert canonical_json(driver, {"label", "evidence_ids"}) == '{"share":0.5,"slot_id":null}'


def test_canonical_json_rejects_nan() -> None:
    with pytest.raises(ValueError, match="JSON compliant"):
        canonical_json(Point(kind=DistKind.POINT, params=PointParams(value=math.nan)))


def test_content_hash_is_sha256_of_canonical_json_without_excluded_fields() -> None:
    a = Driver(slot_id=PRICED_IN, label="first", share=0.5)
    b = Driver(slot_id=PRICED_IN, label="second", share=0.5)
    expected = hashlib.sha256(canonical_json(a, {"label"}).encode()).hexdigest()
    assert content_hash(a, {"label"}) == expected
    assert content_hash(a, {"label"}) == content_hash(b, {"label"})
    assert content_hash(a, set()) != content_hash(b, set())


def test_spec_input_hash_ignores_run_identity_and_stamps() -> None:
    first = make_spec(run_id="run_a")
    second = make_spec(run_id="run_b")
    assert first.input_hash == spec_input_hash(first)
    assert spec_input_hash(first) == spec_input_hash(second)


def test_shock_content_id_depends_on_content_not_on_the_existing_id() -> None:
    shock = make_shock()
    renamed = shock.model_copy(update={"shock_id": "shk_other"})
    changed = shock.model_copy(update={"question": "What if Nvidia's CEO retired?"})
    assert shock_content_id(shock) == shock_content_id(renamed)
    assert shock_content_id(shock) != shock_content_id(changed)
    assert shock_content_id(shock).startswith("shk_")


def test_claim_id_separates_slots_and_quotes_sharing_a_span() -> None:
    base = claim_id("doc_1", (10, 40), "edge:nvda>skhynix:supplier:exists", "q")
    other_slot = claim_id("doc_1", (10, 40), "edge:nvda>mu:supplier:exists", "q")
    other_quote = claim_id("doc_1", (-1, -1), "edge:nvda>mu:supplier:exists", "r")
    missing = claim_id("doc_1", (-1, -1), "edge:nvda>mu:supplier:exists", "q")
    assert len({base, other_slot, other_quote, missing}) == 4
    assert base == claim_id("doc_1", (10, 40), "edge:nvda>skhynix:supplier:exists", "q")
    assert base.startswith("clm_")
    assert len(base) == 20


def test_claim_id_separates_values_tied_inside_one_quote() -> None:
    slot = "edge:msft>anet:customer:exposure"
    plain = claim_id("doc_1", (10, 90), slot, "q")
    first = claim_id("doc_1", (10, 90), slot, "q", value_span=(30, 33))
    second = claim_id("doc_1", (10, 90), slot, "q", value_span=(35, 38))
    assert len({plain, first, second}) == 3
    assert first == claim_id("doc_1", (10, 90), slot, "q", value_span=(30, 33))
