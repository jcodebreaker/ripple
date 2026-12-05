import re
from dataclasses import dataclass, field

from ripple_contracts.enums import ClaimUnit, SlotKind
from ripple_contracts.evidence import find_span, normalise
from ripple_contracts.models import Entity
from ripple_data.seeding.models import SeedClaim, SeedEdge, SeedTable
from ripple_data.seeding.numbers import measure_problem, tied_for, tied_number

MAX_INFERRED_P_EXISTS = 0.7
HEADER_WINDOW = 400
YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")


def name_patterns(entity: Entity) -> list[re.Pattern[str]]:
    names = {entity.name, entity.short_name, *entity.aliases}
    return [re.compile(r"\b" + re.escape(n) + r"\b") for n in sorted(names) if len(n) > 2]


def years_match(table: SeedTable) -> bool:
    header = [int(y) for y in YEAR.findall(table.header)]
    columns = [int(y) for c in table.columns for y in YEAR.findall(c)]
    return len(columns) == len(table.columns) and header == columns


@dataclass
class ClaimFindings:
    problems: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)


class ClaimRules:
    def __init__(self, entities: list[Entity], texts: dict[str, str]) -> None:
        self.patterns = {e.entity_id: name_patterns(e) for e in entities}
        self.texts = texts
        self.findings = ClaimFindings()

    def names(self, quote: str, entity_id: str | None) -> bool:
        return any(p.search(quote) for p in self.patterns.get(entity_id or "", []))

    def name_tie(self, edge: SeedEdge) -> bool:
        return any(
            c.slot_kind == SlotKind.EDGE_EXISTS and self.names(c.quote, edge.src_id)
            for c in edge.claims
        )

    def check(self, where: str, edge: SeedEdge, claim: SeedClaim) -> None:
        if claim.unit != ClaimUnit.FRACTION or claim.value is None:
            return
        notes = self._table(where, claim) if claim.table is not None else self._prose(where, claim)
        if not self.names(claim.quote, claim.object_id):
            notes += self._unnamed(where, edge)
        if notes:
            self.findings.pending.append(f"{where}: value {claim.value}: {'; '.join(notes)}")

    def _prose(self, where: str, claim: SeedClaim) -> list[str]:
        tied = tied_number(claim.quote, claim.value or 0.0)
        if tied is None:
            self.findings.problems.append(f"{where}: value {claim.value} not found in its quote")
            return []
        reason = measure_problem(claim.quote, tied)
        if reason is not None:
            self.findings.problems.append(f"{where}: value {claim.value}: {reason}")
        return []

    def _table(self, where: str, claim: SeedClaim) -> list[str]:
        table = claim.table
        if table is None:
            return []
        if tied_for(claim.quote, claim.value or 0.0, table, claim.period) is None:
            self.findings.problems.append(
                f"{where}: value {claim.value} is not the {claim.period} cell of row {table.row!r}"
            )
        if not self._header_near(claim):
            self.findings.problems.append(
                f"{where}: table header {table.header!r} not found before row {table.row!r}"
            )
        if not years_match(table):
            self.findings.problems.append(
                f"{where}: columns {table.columns} do not follow the header years {table.header!r}"
            )
        return ["table cell read through the recorded column mapping"]

    def _header_near(self, claim: SeedClaim) -> bool:
        text = self.texts.get(claim.doc_url, "")
        span = find_span(text, claim.quote)
        if span is None or claim.table is None:
            return False
        row = text.find(claim.table.row, span[0], span[1])
        window = text[max(0, span[0] - HEADER_WINDOW) : row if row >= 0 else span[0]]
        return normalise(claim.table.header) in normalise(window)

    def _unnamed(self, where: str, edge: SeedEdge) -> list[str]:
        allowed = (
            edge.inferred
            and edge.p_exists is not None
            and edge.p_exists <= MAX_INFERRED_P_EXISTS
            and self.name_tie(edge)
        )
        if not allowed:
            self.findings.problems.append(
                f"{where}: counterparty not named in the quote, so the edge must be inferred, "
                f"have p_exists at most {MAX_INFERRED_P_EXISTS} and a name-tie claim"
            )
        return ["counterparty not named in the quote; name inferred"]
