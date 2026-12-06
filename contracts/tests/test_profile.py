from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from ripple_contracts.enums import (
    AliasKind,
    Calendar,
    ChangeSubject,
    ClaimUnit,
    FactBasis,
    Freshness,
    GraphOp,
    ProfileState,
    RoleClass,
    SlotKind,
)
from ripple_contracts.models import Entity
from ripple_contracts.names import (
    AliasEntry,
    mentioned_entities,
    profile_aliases,
    resolve_mentions,
    seed_aliases,
)
from ripple_contracts.profile import (
    GENESIS_HASH,
    GraphChange,
    ProfileFact,
    ProfileStatus,
    chain_change,
    chain_valid,
    fact_id,
    fact_replaced_by,
    fact_visible,
    freshness,
    profile_state,
    same_fact,
)

T0 = datetime(2026, 1, 10, tzinfo=UTC)


def entity(entity_id: str, name: str, short: str, ticker: str, aliases: list[str]) -> Entity:
    return Entity(
        entity_id=entity_id,
        name=name,
        short_name=short,
        ticker=ticker,
        yf_symbol=ticker,
        country="US",
        calendar=Calendar.US,
        currency="USD",
        role="",
        role_class=RoleClass.CLOUD_BUYER,
        is_hub=False,
        aliases=aliases,
    )


def fact(
    kind: SlotKind = SlotKind.PROFILE_SEGMENT,
    key: str = "cloud",
    obj: str | None = None,
    value: float | None = 0.4,
    recorded_at: datetime = T0,
    valid_from: date = date(2026, 1, 1),
    evidence: tuple[str, ...] = ("clm_a", "clm_b"),
    basis: FactBasis = FactBasis.DERIVED,
) -> ProfileFact:
    return ProfileFact(
        fact_id=fact_id("amzn", kind, key, obj.casefold() if obj else ""),
        entity_id="amzn",
        kind=kind,
        key=key,
        object_name=obj,
        value=value,
        unit=ClaimUnit.FRACTION,
        period="FY2025",
        basis=basis,
        confidence=0.9,
        evidence_ids=list(evidence),
        derivation="segment over total" if basis == FactBasis.DERIVED else None,
        valid_from=valid_from,
        recorded_at=recorded_at,
        pipeline_version="p1",
    )


UNIVERSE = [
    entity("amzn", "Amazon.com, Inc.", "Amazon", "AMZN", []),
    entity("msft", "Microsoft Corporation", "Microsoft", "MSFT", ["Azure"]),
    entity("goog", "Alphabet Inc.", "Google", "GOOGL", ["Gemini"]),
    entity("gem", "Gemini Corp", "Gemini Co", "GEM", ["Gemini"]),
]
AWS = fact(
    SlotKind.PROFILE_ALIAS, "brand", "AWS", None, evidence=("clm_c",), basis=FactBasis.DISCLOSED
)
SUB = fact(
    SlotKind.PROFILE_STRUCTURE,
    "subsidiary",
    "Whole Foods Market",
    None,
    evidence=("clm_d",),
    basis=FactBasis.DISCLOSED,
)


def test_all_names_of_one_company_count_once() -> None:
    aliases = [*seed_aliases(UNIVERSE), *profile_aliases([AWS, SUB, fact()])]
    text = "Amazon said AWS and Whole Foods Market grew, while amazon shoppers and Gemini waited."
    mentions = resolve_mentions(text, aliases)
    assert [m.alias_text for m in mentions] == ["Amazon", "AWS", "Whole Foods Market"]
    assert [m.via_subsidiary for m in mentions] == [False, False, True]
    assert mentioned_entities(text, aliases) == ["amzn"]
    assert mentioned_entities("Amazon.com, Inc. and MSFT", aliases) == ["amzn", "msft"]
    assert mentioned_entities("They sold through the Amazon Marketplace.", aliases) == []
    assert mentioned_entities("a whole foods market chain", aliases) == []


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Amazon will host a call.", []),
        ("Amazon will host a call with Amazon.com, Inc. investors.", ["amzn"]),
        ("AMZN shares fell.", ["amzn"]),
        ("MSFT Ventures invested.", []),
        ("We issued a warrant to Amazon.com NV Investment Holdings LLC.", []),
        ("We sell to Amazon.com and others.", ["amzn"]),
    ],
)
def test_the_verifier_guards_hold_in_the_shared_resolver(text: str, found: list[str]) -> None:
    dotted = AliasEntry(
        text="Amazon.com", entity_id="amzn", alias_kind=AliasKind.SHORT, source="seed"
    )
    assert mentioned_entities(text, [*seed_aliases(UNIVERSE), dotted]) == found


def test_longest_name_wins_and_shared_aliases_never_resolve() -> None:
    aliases = [
        *seed_aliases(UNIVERSE),
        AliasEntry(text="Microsoft", entity_id="msft", alias_kind=AliasKind.SHORT, source="seed"),
    ]
    found = resolve_mentions("Microsoft Corporation and Gemini Co", aliases)
    assert [(m.entity_id, m.alias_text) for m in found] == [
        ("msft", "Microsoft Corporation"),
        ("gem", "Gemini Co"),
    ]


def test_a_figure_needs_its_sources() -> None:
    with pytest.raises(ValidationError, match="evidence"):
        fact(evidence=(), basis=FactBasis.DISCLOSED)
    with pytest.raises(ValidationError, match="both sources"):
        fact(evidence=("clm_a",))
    with pytest.raises(ValidationError, match="profile fact kind"):
        fact(kind=SlotKind.EDGE_EXPOSURE)
    with pytest.raises(ValidationError, match="does not match"):
        ProfileFact.model_validate(fact().model_dump() | {"key": "other"})
    assert fact(value=0.5, evidence=(), basis=FactBasis.CURATED).value == 0.5


def test_as_of_reads_return_what_was_known_then() -> None:
    old = fact()
    new = fact(value=0.5, recorded_at=T0 + timedelta(days=30), valid_from=date(2026, 2, 1))
    assert fact_replaced_by(old, new)
    assert not same_fact(old, new)
    old = old.model_copy(update={"superseded_at": new.recorded_at})
    before = T0 + timedelta(days=10)
    after = T0 + timedelta(days=40)
    assert [f.value for f in (old, new) if fact_visible(f, before)] == [0.4]
    assert [f.value for f in (old, new) if fact_visible(f, after)] == [0.5]
    assert [f.value for f in (old, new) if fact_visible(f, None)] == [0.5]
    assert not fact_visible(new, new.recorded_at)
    closed = fact().model_copy(update={"valid_to": date(2026, 2, 1)})
    assert not fact_replaced_by(closed, new)
    assert fact_replaced_by(
        old.model_copy(update={"superseded_at": None}),
        closed.model_copy(update={"recorded_at": after}),
    )


def test_freshness_and_profile_state_follow_time_only_as_labels() -> None:
    today = date(2026, 12, 5)
    assert [freshness(p, today) for p in ("FY2025", "FY2024", "FY2022", None, "2026-11")] == [
        Freshness.FRESH,
        Freshness.AGEING,
        Freshness.STALE,
        Freshness.STALE,
        Freshness.FRESH,
    ]
    now = datetime(2026, 12, 5, tzinfo=UTC)
    built = ProfileStatus(entity_id="amzn", state=ProfileState.FRESH, last_built_at=now)
    assert profile_state(None, now, 400) == ProfileState.NEVER_BUILT
    assert profile_state(built, now, 400) == ProfileState.FRESH
    assert profile_state(built, now + timedelta(days=401), 400) == ProfileState.STALE
    pending = built.model_copy(update={"pending_filings": 1})
    assert profile_state(pending, now, 400) == ProfileState.STALE


def test_change_chain_detects_tampering() -> None:
    change = GraphChange(
        at=T0,
        subject_kind=ChangeSubject.EDGE,
        subject_id="msft>anet:supplier",
        op=GraphOp.CREATED,
        rule_id="R1",
        trigger="0001",
    )
    first = chain_change(change, 1, GENESIS_HASH)
    second = chain_change(change.model_copy(update={"op": GraphOp.CLOSED}), 2, first.entry_hash)
    assert chain_valid([first, second])
    assert not chain_valid([second, first])
    assert not chain_valid([first, second.model_copy(update={"rule_id": "R6"})])
    assert not chain_valid([first.model_copy(update={"change_id": "chg_x"})])
    assert not chain_valid([first, second.model_copy(update={"seq": 3})])
