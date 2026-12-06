import re
from collections.abc import Sequence
from datetime import datetime

from ripple_contracts.enums import AliasKind, FactBasis, SlotKind
from ripple_contracts.names import AliasEntry, usable
from ripple_contracts.profile import name_key
from ripple_research.profile.exhibit import subsidiary_lines
from ripple_research.profile.facts import (
    CODE_EXHIBIT,
    CODE_TEMPLATE,
    CODE_XBRL,
    Read,
    Reading,
    Source,
    Subject,
    quoted,
    read_fact,
    scoped,
)
from ripple_research.profile.templates import defined_aliases
from ripple_research.profile.xbrl import (
    CUSTOMER_AXIS,
    GEO_AXIS,
    REVENUE_CONCEPTS,
    SEGMENT_AXIS,
    SHARE_CONCEPT,
    XbrlFact,
)

PURE_UNITS = frozenset({"pure", "number", "percent"})
REGIONS = {
    **dict.fromkeys(("us", "usa", "unitedstates", "domestic"), "united_states"),
    **dict.fromkeys(("tw", "taiwan"), "taiwan"),
    **dict.fromkeys(("cn", "china", "chinaincludinghongkong", "prc"), "china"),
    **dict.fromkeys(("hk", "hongkong"), "hong_kong"),
    **dict.fromkeys(("jp", "japan"), "japan"),
    **dict.fromkeys(("kr", "korea", "southkorea", "korearepublicof"), "korea"),
    **dict.fromkeys(("sg", "singapore"), "singapore"),
    **dict.fromkeys(("europe", "europemiddleeastandafrica", "emea"), "europe"),
    **dict.fromkeys(("americas",), "americas"),
    **dict.fromkeys(("asiapacific", "apac"), "asia_pacific"),
    **dict.fromkeys(("nl", "netherlands"), "netherlands"),
    **dict.fromkeys(("il", "israel"), "israel"),
    **dict.fromkeys(("in", "india"), "india"),
    **dict.fromkeys(("ie", "ireland"), "ireland"),
}
ANONYMISED = re.compile(r"^customer [a-z0-9]{1,2}$|^(?:one|two|three|another) customers?$")


def member_label(member: str) -> str:
    stem = member[: -len("Member")] if member.endswith("Member") else member
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", stem).strip()


def _shares(facts: Sequence[XbrlFact], axis: str) -> list[tuple[XbrlFact, XbrlFact]]:
    for concept in REVENUE_CONCEPTS:
        same = [f for f in facts if f.concept == concept and f.unit.casefold() not in PURE_UNITS]
        totals = [f for f in same if f.axis is None]
        members = {f.member: f for f in same if f.axis == axis and f.member}
        if len(totals) == 1 and totals[0].value > 0 and members:
            return [(m, totals[0]) for m in members.values() if 0 <= m.value <= totals[0].value]
    return []


def _share_read(
    source: Source, subject: Subject, part: XbrlFact, total: XbrlFact, now: datetime
) -> Read:
    claims = (
        quoted(source, subject, part.span, CODE_XBRL),
        quoted(source, subject, total.span, CODE_XBRL),
    )
    derivation = f"{part.member} {part.concept} divided by the total {total.concept}, by code"
    reading = Reading(
        round(part.value / total.value, 6), FactBasis.DERIVED, claims, derivation=derivation
    )
    return read_fact(source, subject, reading, now)


def segment_reads(source: Source, facts: Sequence[XbrlFact], now: datetime) -> list[Read]:
    found: list[Read] = []
    for part, total in _shares(facts, SEGMENT_AXIS):
        label = member_label(part.member or "")
        key = scoped(source, name_key(label))
        subject = Subject(SlotKind.PROFILE_SEGMENT, key, object_name=label)
        found.append(_share_read(source, subject, part, total, now))
    for part, total in _shares(facts, GEO_AXIS):
        region = REGIONS.get(re.sub(r"\W", "", member_label(part.member or "")).casefold())
        if region is not None:
            subject = Subject(SlotKind.PROFILE_GEO, scoped(source, region))
            found.append(_share_read(source, subject, part, total, now))
    return found


def exact_entity(label: str, aliases: Sequence[AliasEntry]) -> str | None:
    owners = {a.entity_id for a in usable(aliases) if name_key(a.text) == name_key(label)}
    return owners.pop() if len(owners) == 1 else None


def customer_reads(
    source: Source, facts: Sequence[XbrlFact], aliases: Sequence[AliasEntry], now: datetime
) -> list[Read]:
    found: list[Read] = []
    for fact in facts:
        pure = fact.unit.casefold() in PURE_UNITS
        if fact.concept != SHARE_CONCEPT or fact.axis != CUSTOMER_AXIS or not pure:
            continue
        if not 0.0 < fact.value <= 1.0:
            continue
        label = member_label(fact.member or "")
        named = None if ANONYMISED.match(label.casefold()) else exact_entity(label, aliases)
        if named == source.owner_id:
            continue
        key = scoped(source, "customer")
        subject = Subject(SlotKind.PROFILE_COUNTERPARTY, key, label, named)
        claim = quoted(source, subject, fact.span, CODE_XBRL, fact.value)
        reading = Reading(fact.value, FactBasis.DISCLOSED, (claim,))
        found.append(read_fact(source, subject, reading, now))
    return found


def subsidiary_reads(source: Source, now: datetime) -> list[Read]:
    found: list[Read] = []
    for line in subsidiary_lines(source.text):
        subject = Subject(SlotKind.PROFILE_STRUCTURE, AliasKind.SUBSIDIARY.value, line.name)
        claim = quoted(source, subject, line.span, CODE_EXHIBIT)
        found.append(read_fact(source, subject, Reading(None, FactBasis.DISCLOSED, (claim,)), now))
    return found


def alias_reads(
    source: Source,
    owner_names: Sequence[str],
    subsidiaries: Sequence[str],
    aliases: Sequence[AliasEntry],
    now: datetime,
) -> list[Read]:
    found: list[Read] = []
    for defined in defined_aliases(source.text, [*owner_names, *subsidiaries]):
        taken = exact_entity(defined.alias, aliases)
        if taken is not None and taken != source.owner_id:
            continue
        named_by = source.text[defined.span[0] : defined.span[1]]
        kind = AliasKind.SHORT if any(named_by.startswith(n) for n in owner_names) else None
        kind = kind or AliasKind.SUBSIDIARY
        subject = Subject(SlotKind.PROFILE_ALIAS, kind.value, defined.alias)
        claim = quoted(source, subject, defined.span, CODE_TEMPLATE)
        found.append(read_fact(source, subject, Reading(None, FactBasis.DISCLOSED, (claim,)), now))
    return found
