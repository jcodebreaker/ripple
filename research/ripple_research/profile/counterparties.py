from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ripple_contracts.enums import ClaimUnit, EdgeType, FactBasis, SlotKind, VerifierResult
from ripple_contracts.models import Entity, FilingMeta
from ripple_contracts.names import AliasEntry, Mention, resolve_mentions
from ripple_research.profile.facts import CODE_TEMPLATE, Read, Reading, Source, Subject, read_fact
from ripple_research.profile.facts import quoted as quoted_claim
from ripple_research.profile.templates import PERCENT, sentence_spans
from ripple_research.text.numbers import parse_numbers
from ripple_research.verify.filing import registrants
from ripple_research.verify.quotes import ClaimCheck, Verification, verify_claim

MIN_SENTENCE = 20
MAX_SENTENCE = 400


@dataclass(frozen=True)
class Scan:
    owner: Entity
    universe: Sequence[Entity]
    aliases: Sequence[AliasEntry]
    meta: FilingMeta | None


def _counterparty(entity: Entity, mention: Mention) -> Entity:
    if not mention.via_subsidiary:
        return entity
    return entity.model_copy(update={"aliases": [*entity.aliases, mention.alias_text]})


def _verified(source: Source, scan: Scan, quote: str, party: Entity) -> Verification | None:
    filers = registrants(scan.meta, scan.universe)
    for number in parse_numbers(quote):
        if number.unit != ClaimUnit.FRACTION:
            continue
        check = ClaimCheck(
            quote=quote,
            value=number.value,
            unit=ClaimUnit.FRACTION,
            period=source.period,
            resolved_ids=frozenset({party.entity_id, scan.owner.entity_id}),
            slot_entities=(party, scan.owner),
            universe=scan.universe,
            tier=source.document.tier,
            meta=scan.meta,
            edge_type=EdgeType.SUPPLIER,
        )
        found = verify_claim(source.text, check, filers)
        if found.result == VerifierResult.EXACT and found.value is not None:
            return found
    return None


def _read(
    source: Source, scan: Scan, span: tuple[int, int], mention: Mention, now: datetime
) -> Read | None:
    by_id = {e.entity_id: e for e in scan.universe}
    party = _counterparty(by_id[mention.entity_id], mention)
    quote = source.text[span[0] : span[1]].strip()
    if not MIN_SENTENCE <= len(quote) <= MAX_SENTENCE:
        return None
    verified = _verified(source, scan, quote, party)
    if verified is None or verified.span is None or verified.value is None:
        return None
    via = f" through its subsidiary {mention.alias_text}" if mention.via_subsidiary else ""
    subject = Subject(SlotKind.PROFILE_COUNTERPARTY, "customer", party.name, party.entity_id)
    claim = quoted_claim(source, subject, verified.span, CODE_TEMPLATE, verified.value)
    if verified.period is not None and verified.period != source.period:
        return None
    reading = Reading(
        verified.value,
        FactBasis.DISCLOSED,
        (claim,),
        derivation=f"named{via} in the revenue-share template" if via else None,
    )
    return read_fact(source, subject, reading, now)


def counterparty_reads(source: Source, scan: Scan, now: datetime) -> list[Read]:
    found: dict[str, Read] = {}
    for span in sentence_spans(source.text, PERCENT):
        sentence = source.text[span[0] : span[1]]
        mentions = resolve_mentions(sentence, scan.aliases)
        parties = {m.entity_id: m for m in mentions if m.entity_id != scan.owner.entity_id}
        for mention in parties.values():
            if mention.entity_id not in {e.entity_id for e in scan.universe}:
                continue
            read = _read(source, scan, span, mention, now)
            if read is not None:
                found.setdefault(read.fact.fact_id, read)
    return list(found.values())
