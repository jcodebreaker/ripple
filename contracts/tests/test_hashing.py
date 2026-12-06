import hashlib
import math
from typing import get_args, get_origin

import pytest
from pydantic import BaseModel

from ripple_contracts.dists import Normal, NormalParams, Point, PointParams
from ripple_contracts.enums import DistKind
from ripple_contracts.hashing import (
    SPEC_HASH_EXCLUDED,
    canonical_json,
    claim_id,
    content_hash,
    shock_content_id,
    spec_input_hash,
)
from ripple_contracts.models import Driver, ScenarioSpec
from ripple_contracts.refs import PRICED_IN
from ripple_testing.factories import make_shock, make_spec


def test_canonical_json_is_sorted_compact_repr_floats_and_excludes_fields() -> None:
    dist = Normal(kind=DistKind.NORMAL, params=NormalParams(sigma=0.1, mu=0.5))
    assert canonical_json(dist) == '{"kind":"normal","params":{"mu":0.5,"sigma":0.1}}'
    point = Point(kind=DistKind.POINT, params=PointParams(value=0.1 + 0.2))
    assert canonical_json(point) == '{"kind":"point","params":{"value":0.30000000000000004}}'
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


def test_rewording_the_question_keeps_the_spec_hash() -> None:
    spec = make_spec()
    shock = spec.shock.model_copy(update={"question": "What if Nvidia's CEO retired?"})
    shock = shock.model_copy(update={"shock_id": shock_content_id(shock)})
    reworded = spec.model_copy(update={"shock": shock})
    assert shock.shock_id != spec.shock.shock_id
    assert spec_input_hash(reworded) == spec.input_hash


def _model_in(annotation: object) -> type[BaseModel] | None:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    found = [m for m in map(_model_in, get_args(annotation)) if m is not None]
    return found[0] if found else None


@pytest.mark.parametrize("path", SPEC_HASH_EXCLUDED)
def test_every_excluded_path_names_a_spec_field(path: str) -> None:
    model: type[BaseModel] | None = ScenarioSpec
    listed = False
    for part in path.split("."):
        if part == "*":
            assert listed, path
            listed = False
            continue
        assert model is not None, path
        assert part in model.model_fields, path
        annotation = model.model_fields[part].annotation
        listed = get_origin(annotation) is list
        model = _model_in(annotation)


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
