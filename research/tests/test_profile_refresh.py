import re
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from ripple_contracts.enums import (
    ClaimUnit,
    EdgeType,
    ExposureBasis,
    ExposureKind,
    FactBasis,
    GraphOp,
    LagClass,
    ReviewStatus,
    SlotKind,
    SourceTier,
)
from ripple_contracts.models import PIPELINE_VERSION, Edge, FilingMeta
from ripple_contracts.profile import (
    FilingDocumentRef,
    FilingRef,
    ProfileFact,
    Registrant,
    fact_id,
)
from ripple_research.profile import (
    ProfileServices,
    build_profile,
    migrate_seed,
    poll_filings,
    refresh_if_stale,
    verify_graph,
)
from ripple_research.profile.facts import Source
from ripple_research.profile.links import relink
from ripple_research.profile.templates import Ending
from ripple_testing import FakeFilingSource, InMemoryKB
from ripple_testing.fake_profiles import FakeFilingIndex, InMemoryProfileStore
from ripple_testing.mini_kb import load_mini_kb

FIXTURES = Path(__file__).parent / "profile_fixtures"
FOLDER = "https://www.sec.gov/Archives/edgar/data/1596532/000159653227000010/"
PRIMARY = FOLDER + "anet-20261231.htm"
EXHIBIT = FOLDER + "anet-ex21.htm"
INSTANCE = FOLDER + "anet-20261231_htm.xml"
CIK = "0001596532"
NOW = datetime(2027, 2, 20, 12, tzinfo=UTC)
FILED = date(2027, 2, 12)


def _kb() -> InMemoryKB:
    data = load_mini_kb()
    entities = [
        e.model_copy(update={"cik": CIK}) if e.entity_id == "anet" else e for e in data.entities
    ]
    kb = InMemoryKB(data.model_copy(update={"entities": entities}))
    kb.upsert_edge(
        Edge(
            edge_id="smci>anet:supplier",
            src_id="smci",
            dst_id="anet",
            type=EdgeType.SUPPLIER,
            exposure_kind=ExposureKind.REV_SHARE,
            exposure_basis=ExposureBasis.CLASS_PRIOR,
            exposure_mean=0.05,
            exposure_n_eff=2.0,
            p_exists=0.9,
            sign_prior=0.95,
            lag_class=LagClass.DRIFT,
            period="FY2025",
            confidence=0.5,
            tier=SourceTier.FILING,
            inferred=True,
            valid_from=date(2025, 1, 1),
            recorded_at=datetime(2026, 12, 4, tzinfo=UTC),
            pipeline_version=PIPELINE_VERSION,
        )
    )
    return kb


def _services() -> ProfileServices:
    filing = FilingRef(
        accession="0001596532-27-000010",
        url=PRIMARY,
        form_type="10-K",
        filed=FILED,
        period_of_report=date(2026, 12, 31),
    )
    quarterly = filing.model_copy(
        update={
            "accession": "0001596532-26-000080",
            "form_type": "10-Q",
            "filed": date(2026, 11, 3),
        }
    )
    registrant = Registrant(
        cik=CIK, name="Arista Networks, Inc.", sic="3576", filings=[filing, quarterly]
    )
    index = FakeFilingIndex(
        {CIK: registrant},
        {
            PRIMARY: [
                FilingDocumentRef(url=PRIMARY, document_type="10-K"),
                FilingDocumentRef(url=EXHIBIT, document_type="EX-21.1"),
                FilingDocumentRef(url=INSTANCE, document_type="XML"),
            ]
        },
    )
    meta = FilingMeta(
        url=PRIMARY,
        form_type="10-K",
        document_type="10-K",
        registrant_cik=CIK,
        registrant_name="Arista Networks, Inc.",
        filed=FILED,
        period_of_report=date(2026, 12, 31),
    )
    urls = {PRIMARY: "anet_10k.txt", EXHIBIT: "anet_ex21.txt", INSTANCE: "anet_instance.xml"}
    filings = FakeFilingSource(FIXTURES, urls, {PRIMARY: meta})
    return ProfileServices(_kb(), InMemoryProfileStore(), filings, index, lambda: NOW)


def _current(services: ProfileServices, edge_id: str) -> Edge | None:
    ids = [e.entity_id for e in services.kb.list_entities()]
    return next((e for e in services.kb.edges_between(ids) if e.edge_id == edge_id), None)


async def test_refresh_builds_facts_and_moves_links_once() -> None:
    services = _services()
    report = await build_profile(services, "anet")
    facts = {(f.kind, f.key, f.object_name): f for f in services.store.facts("anet")}
    assert facts[(SlotKind.PROFILE_SEGMENT, "data center", "Data Center")].value == 0.7
    assert facts[(SlotKind.PROFILE_GEO, "americas", None)].value == 0.8
    assert [k[1] for k in facts if k[0] == SlotKind.PROFILE_GEO] == ["americas"]
    customers = {k[2]: f for k, f in facts.items() if k[0] == SlotKind.PROFILE_COUNTERPARTY}
    assert customers["Customer A"].object_entity_id is None
    assert customers["Microsoft"].value == pytest.approx(0.26)
    assert {k[2] for k in facts if k[0] == SlotKind.PROFILE_STRUCTURE} == {
        "Arista Networks Ireland Limited",
        "Awake Security LLC",
        "Arista Networks Singapore Pte. Ltd.",
    }
    assert facts[(SlotKind.PROFILE_ALIAS, "subsidiary", "Awake Security")].evidence_ids
    assert sorted(report.edges_changed) == ["meta>anet:supplier", "msft>anet:supplier"]
    assert report.queued == ["smci>anet:supplier"]
    msft = _current(services, "msft>anet:supplier")
    assert msft is not None
    assert (msft.exposure_mean, msft.period) == (0.26, "FY2026")
    meta = _current(services, "meta>anet:supplier")
    assert meta is not None
    assert meta.exposure_basis == ExposureBasis.DISCLOSED
    smci = _current(services, "smci>anet:supplier")
    assert smci is not None
    assert smci.valid_to is None
    ops = {c.subject_id: c.op for c in services.store.changes() if c.subject_kind == "edge"}
    assert ops == {
        "meta>anet:supplier": GraphOp.CREATED,
        "msft>anet:supplier": GraphOp.VALUE_UPDATED,
    }

    logged = len(services.store.changes())
    again = await build_profile(services, "anet", force=True)
    assert (again.facts_written, again.edges_changed) == (0, [])
    assert len(services.store.changes()) == logged
    assert [(r.kind, r.subject_id) for r in services.store.reviews()] == [
        (GraphOp.CLOSED, "smci>anet:supplier")
    ]


def _figure(quote: str) -> float:
    element = re.search(r">\s*([\d.]+)\s*<", quote)
    if element is not None:
        return float(element[1])
    percent = re.search(r"(\d+(?:\.\d+)?)%", quote)
    assert percent is not None
    return float(percent[1]) / 100


async def test_every_figure_is_read_by_code_from_its_quotes() -> None:
    services = _services()
    await build_profile(services, "anet")
    valued = [f for f in services.store.facts("anet") if f.value is not None]
    assert len(valued) == 6
    for fact in valued:
        claims = [e.claim for e in services.kb.evidence(fact.evidence_ids)]
        assert all(c.extractor_model.startswith("code:") for c in claims)
        figures = sorted((_figure(c.quote) for c in claims), reverse=True)
        expected = round(figures[1] / figures[0], 6) if len(figures) == 2 else figures[0]
        assert fact.value == pytest.approx(expected)


async def test_on_demand_poll_and_audit() -> None:
    services = _services()
    assert migrate_seed(services) > 0
    first = await refresh_if_stale(services, "anet", stale_days=400, deadline_s=5.0)
    assert first is not None
    assert first.accession == "0001596532-27-000010"
    assert await refresh_if_stale(services, "anet", stale_days=400, deadline_s=5.0) is None
    assert [r.entity_id for r in await poll_filings(services)] == []
    no_filings = await build_profile(services, "nvda")
    assert no_filings.note is not None
    assert "no SEC filings" in no_filings.note
    assert verify_graph(services) == []
    assert [r.subject_id for r in services.store.reviews()] == ["smci>anet:supplier"]
    assert {f.review_status for f in services.store.facts("anet")} == {ReviewStatus.AUTO}
    assert services.store.seen_filings("anet") == {"0001596532-27-000010"}


def _named(customer: str, period: str) -> ProfileFact:
    year = int(period[2:]) + 1
    return ProfileFact(
        fact_id=fact_id("anet", SlotKind.PROFILE_COUNTERPARTY, "customer", customer),
        entity_id="anet",
        kind=SlotKind.PROFILE_COUNTERPARTY,
        key="customer",
        object_name=customer,
        object_entity_id=customer,
        value=0.1,
        unit=ClaimUnit.FRACTION,
        period=period,
        basis=FactBasis.DISCLOSED,
        confidence=0.9,
        evidence_ids=["clm_1"],
        valid_from=date(year, 2, 1),
        recorded_at=datetime(year, 2, 1, tzinfo=UTC),
        pipeline_version=PIPELINE_VERSION,
    )


async def _relink(services: ProfileServices, subsidiary: bool) -> list[str]:
    document, text = await services.filings.fetch(PRIMARY)
    source = Source(document, text, "anet", "FY2026", FILED, "0001596532-27-000010")
    ending = Ending("smci", "customer", (0, 1), subsidiary)
    result = relink(services, services.kb.get_entity("anet"), [ending], source, None)
    assert result.changed == []
    return result.queued


@pytest.mark.parametrize("subsidiary", [False, True])
async def test_endings_and_drops_wait_for_review_one_per_link(subsidiary: bool) -> None:
    services = _services()
    for customer, period in [("smci", "FY2023"), ("msft", "FY2024"), ("msft", "FY2025")]:
        services.store.upsert_fact(_named(customer, period))
    before = _current(services, "smci>anet:supplier")
    assert await _relink(services, subsidiary) == ["smci>anet:supplier"]
    assert _current(services, "smci>anet:supplier") == before
    assert services.store.changes() == []
    [review] = services.store.reviews()
    assert review.kind == GraphOp.CLOSED
    assert ("subsidiary" in review.reason) is subsidiary
