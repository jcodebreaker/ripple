import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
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


@dataclass(frozen=True)
class Follow:
    filing: FilingRef
    files: dict[str, str]
    documents: tuple[str, ...] = ()
    meta: bool = True


def _services(follow: Sequence[Follow] = ()) -> ProfileServices:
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
        cik=CIK,
        name="Arista Networks, Inc.",
        sic="3576",
        filings=[filing, quarterly, *(f.filing for f in follow)],
    )
    documents = {
        PRIMARY: [
            FilingDocumentRef(url=PRIMARY, document_type="10-K"),
            FilingDocumentRef(url=EXHIBIT, document_type="EX-21.1"),
            FilingDocumentRef(url=INSTANCE, document_type="XML"),
        ]
    }
    for extra in follow:
        documents[extra.filing.url] = [
            FilingDocumentRef(url=extra.filing.url, document_type=extra.filing.form_type),
            *(FilingDocumentRef(url=url, document_type="XML") for url in extra.documents),
        ]
    index = FakeFilingIndex({CIK: registrant}, documents)
    meta = {
        f.url: FilingMeta(
            url=f.url,
            form_type=f.form_type,
            document_type=f.form_type,
            registrant_cik=CIK,
            registrant_name="Arista Networks, Inc.",
            filed=f.filed,
            period_of_report=f.period_of_report,
        )
        for f in [filing, *(x.filing for x in follow if x.meta)]
    }
    urls = {PRIMARY: "anet_10k.txt", EXHIBIT: "anet_ex21.txt", INSTANCE: "anet_instance.xml"}
    for extra in follow:
        urls.update(extra.files)
    filings = FakeFilingSource(FIXTURES, urls, meta)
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


def _follow(
    accession: str,
    form: str,
    filed: date,
    period: date | None,
    fixture: str | None,
    items: Sequence[str] = (),
    instance: str | None = None,
) -> Follow:
    folder = FOLDER.replace("000159653227000010", accession.replace("-", ""))
    url = folder + "primary.htm"
    filing = FilingRef(
        accession=accession,
        url=url,
        form_type=form,
        filed=filed,
        period_of_report=period,
        items=list(items),
    )
    files = {} if fixture is None else {url: fixture}
    if instance is None:
        return Follow(filing, files)
    return Follow(filing, {**files, folder + "q_htm.xml": instance}, (folder + "q_htm.xml",))


def _edge_ops(services: ProfileServices) -> list[tuple[str, GraphOp, str]]:
    return [
        (c.subject_id, c.op, c.rule_id)
        for c in services.store.changes()
        if c.subject_kind == "edge"
    ]


async def _poll_twice(services: ProfileServices) -> None:
    await build_profile(services, "anet")
    logged = len(services.store.changes())
    reports = await poll_filings(services)
    assert reports
    assert len(services.store.changes()) > logged
    settled = len(services.store.changes())
    assert [r.facts_written for r in await poll_filings(services)] == []
    assert len(services.store.changes()) == settled
    assert verify_graph(services) == []


async def test_quarterly_figures_fill_gaps_but_never_resize_an_annual_figure() -> None:
    quarter = _follow(
        "0001596532-27-000020",
        "10-Q",
        date(2027, 5, 4),
        date(2027, 3, 31),
        "anet_10q.txt",
        instance="anet_10q_instance.xml",
    )
    services = _services([quarter])
    await _poll_twice(services)
    facts = {(f.key, f.object_entity_id): f for f in services.store.facts("anet")}
    assert facts[("quarterly:data center", None)].value == 0.76
    assert facts[("quarterly:customer", "msft")].value == 0.3
    assert facts[("quarterly:customer", "smci")].period == "FY2027-Q1"
    assert ("quarterly:customer", "avgo") not in facts
    msft = _current(services, "msft>anet:supplier")
    assert msft is not None
    assert (msft.exposure_mean, msft.period) == (0.26, "FY2026")
    smci = _current(services, "smci>anet:supplier")
    assert smci is not None
    assert (smci.exposure_mean, smci.period, smci.exposure_basis) == (
        0.12,
        "FY2027-Q1",
        ExposureBasis.DISCLOSED,
    )
    assert ("smci>anet:supplier", GraphOp.VALUE_UPDATED, "R2") in _edge_ops(services)
    assert services.store.seen_filings("anet") >= {quarter.filing.accession}


async def test_current_reports_add_links_and_queue_every_ending() -> None:
    agreement = _follow(
        "0001596532-27-000030", "8-K", date(2027, 3, 10), None, "anet_8k.txt", ("1.01", "1.02")
    )
    earnings = _follow("0001596532-27-000031", "8-K", date(2027, 4, 30), None, None, ("2.02",))
    services = _services([agreement, earnings])
    await build_profile(services, "anet")
    before = _current(services, "smci>anet:supplier")
    await _poll_twice(services)
    created = _current(services, "avgo>anet:customer")
    assert created is not None
    assert (created.exposure_basis, created.inferred, created.period) == (
        ExposureBasis.CLASS_PRIOR,
        True,
        "2027-03",
    )
    assert ("avgo>anet:customer", GraphOp.CREATED, "R1") in _edge_ops(services)
    assert _current(services, "mu>anet:supplier") is None
    assert _current(services, "smci>anet:supplier") == before
    assert [(r.kind, r.subject_id) for r in services.store.reviews()] == [
        (GraphOp.CLOSED, "smci>anet:supplier")
    ]
    assert earnings.filing.accession not in services.store.seen_filings("anet")


async def test_an_amendment_restates_only_a_changed_stored_figure() -> None:
    amended = _follow(
        "0001596532-27-000040", "10-K/A", date(2027, 4, 20), date(2026, 12, 31), "anet_10ka.txt"
    )
    older = _follow("0001596532-25-000040", "10-K/A", date(2027, 4, 21), date(2024, 12, 31), None)
    services = _services([amended, older])
    await _poll_twice(services)
    msft = _current(services, "msft>anet:supplier")
    assert msft is not None
    assert (msft.exposure_mean, msft.period) == (0.28, "FY2026")
    assert ("msft>anet:supplier", GraphOp.RESTATED, "R4") in _edge_ops(services)
    by_customer = {
        f.object_entity_id: services.store.fact_history(f.fact_id)
        for f in services.store.facts("anet")
        if f.key == "customer" and f.object_entity_id
    }
    assert [v.value for v in by_customer["msft"]] == [pytest.approx(0.26), pytest.approx(0.28)]
    assert len(by_customer["meta"]) == 1
    assert older.filing.accession not in services.store.seen_filings("anet")


def _customer_history(services: ProfileServices, customer: str) -> list[float | None]:
    return [
        v.value
        for f in services.store.facts("anet")
        if f.key == "customer" and f.object_entity_id == customer
        for v in services.store.fact_history(f.fact_id)
    ]


async def test_a_complete_amendment_keeps_the_tagged_figure_over_the_rounded_sentence() -> None:
    first, second = (
        _follow(
            accession,
            "10-K/A",
            filed,
            date(2026, 12, 31),
            "anet_10ka_full.txt",
            instance="anet_10ka_instance.xml",
        )
        for accession, filed in [
            ("0001596532-27-000041", date(2027, 4, 20)),
            ("0001596532-27-000042", date(2027, 5, 20)),
        ]
    )
    services = _services([first, second])
    await build_profile(services, "anet")
    reports = {r.accession: r.facts_written for r in await poll_filings(services)}
    assert reports[first.filing.accession] == 1
    assert reports[second.filing.accession] == 0
    assert _customer_history(services, "msft") == [pytest.approx(0.26), pytest.approx(0.2634)]
    assert len(_customer_history(services, "meta")) == 1


async def test_a_failing_follow_up_is_tried_three_times_and_others_still_read() -> None:
    broken = _follow("0001596532-27-000050", "10-Q", date(2027, 5, 4), date(2027, 3, 31), None)
    unknown = _follow(
        "0001596532-27-000051", "8-K", date(2027, 5, 5), None, "anet_8k.txt", ("1.01",)
    )
    unknown = replace(unknown, meta=False)
    agreement = _follow(
        "0001596532-27-000052", "8-K", date(2027, 5, 6), None, "anet_8k.txt", ("1.01",)
    )
    services = _services([broken, unknown, agreement])
    await build_profile(services, "anet")
    notes: list[str] = []
    for _ in range(4):
        reports = await poll_filings(services)
        notes += [r.note or "" for r in reports if r.accession == broken.filing.accession]
        assert _current(services, "avgo>anet:customer") is not None
    assert len(notes) == 3
    assert "could not be read (1)" in notes[0]
    assert "could not be read (2)" in notes[1]
    assert notes[2].startswith("gave up")
    seen = services.store.seen_filings("anet")
    assert broken.filing.accession in seen
    assert agreement.filing.accession in seen
    assert unknown.filing.accession not in seen


def _closed(edge: Edge, **update: object) -> Edge:
    return edge.model_copy(
        update={
            **update,
            "valid_to": date(2026, 6, 30),
            "recorded_at": datetime(2026, 12, 5, tzinfo=UTC),
        }
    )


@pytest.mark.parametrize("route", ["agreement", "quarter"])
async def test_a_closed_link_is_reopened_only_through_review(route: str) -> None:
    if route == "agreement":
        follow = _follow(
            "0001596532-27-000030", "8-K", date(2027, 3, 10), None, "anet_8k.txt", ("1.01",)
        )
        edge_id = "avgo>anet:customer"
        update: dict[str, object] = {"edge_id": edge_id, "src_id": "avgo", "type": "customer"}
    else:
        follow = _follow(
            "0001596532-27-000020",
            "10-Q",
            date(2027, 5, 4),
            date(2027, 3, 31),
            "anet_10q.txt",
            instance="anet_10q_instance.xml",
        )
        edge_id = "smci>anet:supplier"
        update = {}
    services = _services([follow])
    smci = _current(services, "smci>anet:supplier")
    assert smci is not None
    services.kb.upsert_edge(_closed(smci, **update))
    await build_profile(services, "anet")
    await poll_filings(services)
    assert _current(services, edge_id) is None
    assert (GraphOp.CREATED, edge_id) in [(r.kind, r.subject_id) for r in services.store.reviews()]
    assert edge_id not in [subject for subject, _, _ in _edge_ops(services)]


async def test_quarters_size_a_link_forward_but_a_smaller_quarter_waits_for_review() -> None:
    quarters = [
        ("0001596532-27-000020", "10-Q", date(2027, 5, 4), date(2027, 3, 31), "anet_10q.txt"),
        ("0001596532-27-000021", "10-Q", date(2027, 8, 4), date(2027, 6, 30), None),
        ("0001596532-27-000022", "10-Q", date(2027, 11, 3), date(2027, 9, 30), None),
        ("0001596532-27-000023", "10-Q/A", date(2027, 12, 1), date(2027, 9, 30), None),
    ]
    instances = [
        "anet_10q_instance.xml",
        "anet_10q2_instance.xml",
        "anet_10q3_instance.xml",
        "anet_10q3a_instance.xml",
    ]
    follow = [
        _follow(a, form, filed, period, text or "anet_10q_later.txt", instance=instance)
        for (a, form, filed, period, text), instance in zip(quarters, instances, strict=True)
    ]
    services = _services(follow)
    await build_profile(services, "anet")
    await poll_filings(services)
    smci = _current(services, "smci>anet:supplier")
    assert smci is not None
    assert (smci.exposure_mean, smci.period) == (0.16, "FY2027-Q3")
    ops = [(op, rule) for subject, op, rule in _edge_ops(services) if subject == smci.edge_id]
    assert ops == [
        (GraphOp.VALUE_UPDATED, "R2"),
        (GraphOp.VALUE_UPDATED, "R2"),
        (GraphOp.RESTATED, "R4"),
    ]
    sizes = [e.exposure_mean for e in services.kb.edge_history(smci.edge_id)]
    assert 0.08 not in sizes
    [review] = [r for r in services.store.reviews() if r.kind == GraphOp.VALUE_UPDATED]
    assert review.subject_id == smci.edge_id
    assert "smaller share" in review.reason
