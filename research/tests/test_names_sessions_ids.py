import hashlib
from datetime import UTC, date, datetime

import pytest

from ripple_contracts.dists import Beta, BetaParams
from ripple_contracts.enums import (
    ClaimUnit,
    DistKind,
    EdgeType,
    SlotKind,
    SlotStatus,
    SourceTier,
    VerifierResult,
)
from ripple_contracts.models import Document, FilingMeta, Slot
from ripple_research.schemas import ExtractedClaim
from ripple_research.text.names import is_mentioned, resolve_name
from ripple_research.verify.claims import ClaimInput, check_claim
from ripple_research.verify.events import event_session
from ripple_research.verify.quotes import ClaimCheck, verify_claim
from ripple_research.verify.sessions import NEW_YORK, half_days, reaction_session
from ripple_testing.research import analogue_entity, annual_meta, research_kb

NOW = datetime(2026, 12, 4, tzinfo=UTC)
UNIVERSE = research_kb().list_entities()
BY_ID = {e.entity_id: e for e in UNIVERSE}
ANET = BY_ID["anet"]
EXTRA = [
    analogue_entity(
        ("honhai", "Hon Hai Precision Industry Co. Ltd.", "Foxconn", "HNHPF", "", "Hon Hai")
    ),
    analogue_entity(("wistron", "Wistron Corporation", "Wistron", "WSTRF", "", "Wistron Corp")),
    analogue_entity(("dell", "Dell Technologies Inc.", "Dell", "DELL", "", "Dell Technologies")),
]
NAMES = [*UNIVERSE, *EXTRA]
NAMED = {e.entity_id: e for e in NAMES}


@pytest.mark.parametrize(
    ("text", "entity_id"),
    [
        ("Samsung SDI accounted for 15% of our revenue.", "samsung"),
        ("Samsung Biologics", "samsung"),
        ("Foxconn Industrial Internet", "honhai"),
        ("Wistron NeWeb Corporation", "wistron"),
        ("Intel Capital invested", "intc"),
        ("Dell Medical School", "dell"),
        ("Microsoft Research", "msft"),
        ("TSMC Arizona", "tsmc"),
    ],
)
def test_a_single_word_name_before_another_capitalised_word_does_not_match(
    text: str, entity_id: str
) -> None:
    assert not is_mentioned(text, NAMED[entity_id])
    assert entity_id not in [e.entity_id for e in resolve_name(text, NAMES)]


def test_single_word_names_still_match_before_suffixes_and_punctuation() -> None:
    assert is_mentioned("Intel Corp. reported", NAMED["intc"])
    assert is_mentioned("We sell to Wistron, Dell and Foxconn.", NAMED["wistron"])
    assert is_mentioned("We sell to Dell and others.", NAMED["dell"])
    assert [e.entity_id for e in resolve_name("Intel", NAMES)] == ["intc"]
    assert [e.entity_id for e in resolve_name("Samsung Electronics", NAMES)] == ["samsung"]


@pytest.mark.parametrize(
    ("sentence", "counterparty"),
    [
        ("Samsung SDI accounted for 15% of our total revenue in fiscal 2025.", "samsung"),
        (
            "Foxconn Industrial Internet accounted for 15% of our total revenue in fiscal 2025.",
            "honhai",
        ),
        ("Wistron NeWeb accounted for 15% of our total revenue in fiscal 2025.", "wistron"),
    ],
)
def test_another_company_with_a_shared_first_word_is_not_the_counterparty(
    sentence: str, counterparty: str
) -> None:
    entities = (NAMED[counterparty], ANET)
    check = ClaimCheck(
        quote=sentence,
        value=0.15,
        unit=ClaimUnit.FRACTION,
        period="FY2025",
        resolved_ids=frozenset(e.entity_id for e in entities),
        slot_entities=entities,
        universe=NAMES,
        meta=annual_meta(ANET.cik),
        edge_type=EdgeType.SUPPLIER,
    )
    found = verify_claim("Arista Networks annual report. " + sentence, check, {"anet"})
    assert found.result == VerifierResult.FAILED


def test_half_day_closes_follow_the_nyse_calendar() -> None:
    assert half_days(2025) == {date(2025, 7, 3), date(2025, 11, 28), date(2025, 12, 24)}
    assert half_days(2026) == {date(2026, 11, 27), date(2026, 12, 24)}
    assert date(2021, 12, 24) not in half_days(2021)
    assert date(2023, 7, 3) in half_days(2023)


@pytest.mark.parametrize(
    ("moment", "session"),
    [
        (datetime(2025, 11, 28, 13, 0, tzinfo=NEW_YORK), date(2025, 12, 1)),
        (datetime(2025, 11, 28, 12, 59, tzinfo=NEW_YORK), date(2025, 11, 28)),
        (datetime(2025, 12, 24, 13, 30, tzinfo=NEW_YORK), date(2025, 12, 26)),
        (datetime(2025, 7, 3, 14, 0, tzinfo=NEW_YORK), date(2025, 7, 7)),
        (datetime(2025, 7, 2, 14, 0, tzinfo=NEW_YORK), date(2025, 7, 2)),
    ],
)
def test_acceptance_after_a_half_day_close_rolls_forward(moment: datetime, session: date) -> None:
    assert reaction_session(moment) == session


@pytest.mark.parametrize(
    ("text", "rolled"),
    [
        ("Results released after the close on February 1, 2023.", False),
        ("The board met after the close of the quarter.", False),
        ("Results released after the market close.", True),
        ("Results released after market close.", True),
        ("Results released after the close of trading.", True),
        ("Results released after trading closed.", True),
    ],
)
def test_after_the_close_needs_market_or_trading(text: str, rolled: bool) -> None:
    session = event_session(None, text, "", date(2023, 2, 1))
    assert session == (date(2023, 2, 2) if rolled else date(2023, 2, 1))


def _slot() -> Slot:
    return Slot(
        slot_id="edge:msft>anet:supplier:exposure",
        kind=SlotKind.EDGE_EXPOSURE,
        subject_id="anet",
        label="l",
        dist=Beta(kind=DistKind.BETA, params=BetaParams(mean=0.05, n_eff=4)),
        confidence=0.2,
        n_eff=4,
        status=SlotStatus.OPEN,
    )


@pytest.mark.parametrize(
    ("quote", "meta"),
    [
        (
            "Sales to Microsoft represented 26%, 20% and 18% of our total revenue for "
            "fiscal 2025, 2024 and 2023, respectively.",
            annual_meta(ANET.cik, form="10-Q"),
        ),
        (
            "Sales to Microsoft represented 26%, 20% and 18% of our cloud revenue for "
            "fiscal 2025, 2024 and 2023, respectively.",
            annual_meta(ANET.cik),
        ),
    ],
)
def test_rejected_values_keep_distinct_identities(quote: str, meta: FilingMeta) -> None:
    text = f"Arista Networks annual report. {quote}"
    sha = hashlib.sha256(text.encode()).hexdigest()
    document = Document(
        doc_id="doc_" + sha[:16],
        url="https://www.sec.gov/Archives/edgar/data/1596532/x/anet-10k.htm",
        title="Arista Networks",
        publisher="SEC",
        tier=SourceTier.FILING,
        published_at=date(2026, 2, 17),
        fetched_at=NOW,
        sha256=sha,
        storage_path="x",
    )
    ids = []
    for value in (0.26, 0.20, 0.18):
        claim = ExtractedClaim(
            slot_id="edge:msft>anet:supplier:exposure",
            quote=quote,
            value=value,
            unit="fraction",
            period=None,
            subject="Microsoft",
            object="Arista Networks",
        )
        item = ClaimInput(claim, _slot(), document, text, "msft", UNIVERSE, "m", meta)
        checked = check_claim(item, NOW)
        assert not checked.accepted
        ids.append(checked.evidence.evidence_id)
    assert len(set(ids)) == 3
