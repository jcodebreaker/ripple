import json
from datetime import UTC, date, datetime

from ripple_contracts.enums import ClaimUnit, FactBasis, SlotKind
from ripple_contracts.models import PIPELINE_VERSION
from ripple_contracts.profile import ProfileFact, fact_id
from ripple_contracts.world import Channel, NotedChannel, Region, WorldEvent
from ripple_research.world.channels import (
    ChannelFinding,
    ExposureFact,
    FactKind,
    ShareCategory,
    Why,
    WorldEvidence,
    WorldResearch,
    WorldRole,
    evidence_id,
    regional_facts,
)
from ripple_research.world.pack import BACKTICK_ESCAPE, build_channel_pack
from ripple_research.world.sources import WorldTier
from ripple_testing.fake_profiles import InMemoryProfileStore
from ripple_testing.world_fakes import FAKE_AS_OF, fake_catalogue, fake_library
from ripple_testing.world_fixture import us_iran_event

OIL_URL = "https://www.eia.gov/analysis/strait-transit.htm"
TABLE_URL = "https://www.eia.gov/data/table-seven.htm"
WIRE_URL = "https://www.reuters.com/world/fighting-update"
OIL_QUOTE = "Brent rose to $85.40 a barrel as about seventeen million barrels a day were at risk"
TABLE_QUOTE = "2024 12.1 13.4 2025 14.2 15.9 2026 16.0 17.3"
WIRE_QUOTE = "Officials said strikes on military sites continued overnight"
ID_KEYS = ("_id", "_ids", "_version")


def evidence(url: str, quote: str, tier: WorldTier, published: date) -> WorldEvidence:
    return WorldEvidence(
        evidence_id=evidence_id(url, quote),
        url=url,
        tier=tier,
        published_at=published,
        quote=quote,
        passage=f"Report on {published:%B %Y}. {quote}. Prices up 4% on the week, `per` filing.",
    )


def taiwan_event() -> WorldEvent:
    return us_iran_event().model_copy(update={"region": Region.TAIWAN_STRAIT})


def profiles() -> InMemoryProfileStore:
    store = InMemoryProfileStore()
    store.upsert_fact(
        ProfileFact(
            fact_id=fact_id("zzsl", SlotKind.PROFILE_GEO, "taiwan", ""),
            entity_id="zzsl",
            kind=SlotKind.PROFILE_GEO,
            key="taiwan",
            value=0.31,
            unit=ClaimUnit.FRACTION,
            period="FY2025",
            basis=FactBasis.DISCLOSED,
            confidence=0.9,
            evidence_ids=["clm_0000000000000001"],
            valid_from=date(2026, 2, 1),
            recorded_at=datetime(2026, 2, 2, tzinfo=UTC),
            pipeline_version=PIPELINE_VERSION,
        )
    )
    return store


def research(event: WorldEvent, drop_wire: bool = False) -> WorldResearch:
    oil = evidence(OIL_URL, OIL_QUOTE, WorldTier.OFFICIAL, date(2026, 11, 20))
    table = evidence(TABLE_URL, TABLE_QUOTE, WorldTier.OFFICIAL, date(2026, 11, 2))
    table = table.model_copy(update={"passage": TABLE_QUOTE})
    wire = evidence(WIRE_URL, WIRE_QUOTE, WorldTier.NEWS, date(2026, 12, 3))
    items = [oil, table] if drop_wire else [oil, table, wire]
    findings = []
    for channel in sorted(Channel, key=lambda c: c.value):
        role = WorldRole.ENERGY_SHIPPING if channel is Channel.OIL else WorldRole.RATES_FX_RISK
        if channel is Channel.OIL:
            findings.append(
                ChannelFinding(
                    channel=channel,
                    role=role,
                    applies="yes",
                    direction="up",
                    whys=[Why.SUPPLY_DISRUPTION],
                    evidence_ids=[oil.evidence_id],
                )
            )
        elif channel is Channel.NATURAL_GAS:
            findings.append(
                ChannelFinding(
                    channel=channel,
                    role=WorldRole.ENERGY_SHIPPING,
                    applies="yes",
                    direction="up",
                    whys=[Why.SUPPLY_DISRUPTION],
                    evidence_ids=[table.evidence_id],
                )
            )
        else:
            findings.append(
                ChannelFinding(channel=channel, role=role, applies="unclear", direction="unclear")
            )
    regional = regional_facts(profiles(), {"stk_silica_logic": "zzsl"}, event)
    return WorldResearch(
        event_id=event.event_id,
        as_of=event.as_of,
        evidence=sorted(items, key=lambda e: e.evidence_id),
        channels=findings,
        facts=[
            *regional,
            ExposureFact(
                target_id="stk_northwind_air",
                kind=FactKind.INPUT_COST,
                evidence_ids=[oil.evidence_id],
            ),
        ],
        noted=[NotedChannel(text="Port inspections", evidence_ids=[oil.evidence_id])],
        now_evidence_ids=[] if drop_wire else [wire.evidence_id],
        refusals=[],
        searches=3,
    )


def numbers_outside_ids(node: object, key: str = "") -> list[str]:
    if isinstance(node, dict):
        return [bad for k, v in node.items() for bad in numbers_outside_ids(v, k)]
    if isinstance(node, list):
        return [bad for v in node for bad in numbers_outside_ids(v, key)]
    if isinstance(node, bool):
        return []
    if isinstance(node, int | float):
        return [f"{key}={node}"]
    exempt = key.endswith(ID_KEYS) or key == "as_of"
    bare = node.replace(BACKTICK_ESCAPE, "") if isinstance(node, str) else ""
    if isinstance(node, str) and not exempt and any(c.isdigit() for c in bare):
        return [f"{key}={node}"]
    return []


def test_the_channel_pack_is_deterministic_digit_free_and_carries_no_prices() -> None:
    event = taiwan_event()
    found = research(event)
    library = list(fake_library().events)
    rows = list(fake_catalogue().rows)
    first = build_channel_pack(event, found, library, rows)
    library.reverse()
    rows = rows[1::2] + rows[::2]
    again = build_channel_pack(event, found, library, rows)
    assert first.pack_hash == again.pack_hash
    assert first.pack.model_dump_json() == again.pack.model_dump_json()
    other = build_channel_pack(event, research(event, drop_wire=True), library, rows)
    assert other.pack_hash != first.pack_hash

    pack = first.pack
    dumped = pack.model_dump(mode="json")
    assert numbers_outside_ids(dumped) == []
    text = json.dumps(dumped)
    assert "$" not in text
    assert "%" not in text
    oil_text = next(
        p.text for p in pack.passages if p.evidence_id == evidence_id(OIL_URL, OIL_QUOTE)
    )
    assert "rose to [number] a barrel as about [number] barrels a day" in oil_text
    assert "seventeen" not in oil_text
    assert "`" not in text
    assert BACKTICK_ESCAPE in oil_text

    assert [v.version_id for v in pack.versions] == sorted(v.version_id for v in event.versions)
    assert [c.channel for c in pack.channels] == sorted(Channel, key=lambda c: c.value)
    table_id = evidence_id(TABLE_URL, TABLE_QUOTE)
    assert table_id not in {p.evidence_id for p in pack.passages}
    gas = pack.channel(Channel.NATURAL_GAS)
    assert (gas.cited, gas.applies, gas.evidence_ids) == (False, "unclear", [])
    assert pack.channel(Channel.OIL).cited
    assert [p.now for p in pack.passages if p.tier is WorldTier.NEWS] == [True]
    assert {a.event_id for a in pack.analogues} == {e.event_id for e in fake_library().events}
    regional = [e for e in pack.exposures if e.kind is FactKind.REGIONAL_REVENUE]
    assert [(e.target_id, e.region, e.share) for e in regional] == [
        ("stk_silica_logic", "taiwan", ShareCategory.LARGE)
    ]
    assert pack.as_of == FAKE_AS_OF
