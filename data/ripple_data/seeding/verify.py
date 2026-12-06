from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ripple_contracts.enums import ExposureBasis, ShockClass, SlotKind
from ripple_contracts.evidence import find_span
from ripple_contracts.models import Entity
from ripple_contracts.refs import EdgeId
from ripple_data.doc_ids import text_sha256
from ripple_data.seeding.claim_rules import ClaimRules
from ripple_data.seeding.files import SeedDocument, SeedFiles
from ripple_data.seeding.light_names import light_name_problems
from ripple_data.seeding.lock import LOCK_HEAD, chain_problems, check_lock, read_lock, version_key
from ripple_data.seeding.models import PriorTable, SeedClaim, SeedEdge, SeedEvent
from ripple_data.seeding.periods import year_end_problems
from ripple_data.seeding.redact import personal_data

ENTITY_COUNT = 42
HUB_COUNT = 7
QUOTE_MIN = 20
QUOTE_MAX = 400
ANONYMISED_PRIOR = "anonymised_customer"
MIN_EVENTS = {ShockClass.KEY_PERSON_DEPARTURE: 15, ShockClass.CUSTOMER_SPEND_CUT: 12}
FEATURES = {
    ShockClass.KEY_PERSON_DEPARTURE: {
        "onset": {"sudden", "planned"},
        "successor": {"insider", "outsider", "unnamed"},
        "founder": {"yes", "no"},
    },
    ShockClass.CUSTOMER_SPEND_CUT: {"onset": {"sudden", "planned"}, "size": {"small", "large"}},
}


@dataclass
class SeedReport:
    problems: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    unlocked: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.problems


class SeedVerifier:
    def __init__(self, files: SeedFiles, lock_head: str = LOCK_HEAD) -> None:
        self.files = files
        self.lock_head = lock_head
        self.report = SeedReport()
        self.priors: PriorTable = files.priors()
        self.texts: dict[str, str] = {}
        self.entity_ids: set[str] = set()
        self.entities: list[Entity] = []
        self.rules = ClaimRules([], {})

    def problem(self, text: str) -> None:
        self.report.problems.append(text)

    def run(self) -> SeedReport:
        self._entities()
        self._documents(self.files.documents())
        self.rules = ClaimRules(self.entities, self.texts)
        edges = self.files.edges()
        for edge in edges:
            self._edge(edge)
        self._edge_ids(edges)
        self.report.problems += year_end_problems(edges, self.files.annual_reports())
        events = self.files.events()
        for event in events:
            self._event(event)
        self._event_counts(events)
        self.report.problems += light_name_problems(self.files.root, self.files.entities(), events)
        self.report.problems += self.rules.findings.problems
        self.report.pending += list(dict.fromkeys(self.rules.findings.pending))
        self.report.counts.update(
            entities=len(self.entity_ids),
            edges=len({e.edge_id for e in edges if e.valid_to is None}),
            edge_versions=len(edges),
            documents=len(self.texts),
            events=len(events),
        )
        return self.report

    def _entities(self) -> None:
        entities = self.files.entities()
        self.entities = entities
        self.entity_ids = {e.entity_id for e in entities}
        if len(entities) != ENTITY_COUNT or len(self.entity_ids) != ENTITY_COUNT:
            self.problem(f"expected {ENTITY_COUNT} distinct entities, found {len(entities)}")
        hubs = sum(1 for e in entities if e.is_hub)
        if hubs != HUB_COUNT:
            self.problem(f"expected {HUB_COUNT} hubs, found {hubs}")

    def _documents(self, documents: list[SeedDocument]) -> None:
        for document in documents:
            if document.sha256 is None:
                self.problem(f"document {document.url} has no snapshot")
                continue
            path = self.files.docs_dir / f"{document.sha256}.txt"
            if not path.is_file():
                self.problem(f"snapshot of {document.url} is missing")
                continue
            text = path.read_text("utf-8")
            if text_sha256(text) != document.sha256:
                self.problem(f"snapshot of {document.url} does not match its sha256")
            if personal_data(text):
                self.problem(f"snapshot of {document.url} holds an email address or phone number")
            self.texts[document.url] = text

    def _quote(self, where: str, url: str, quote: str) -> None:
        if not QUOTE_MIN <= len(quote) <= QUOTE_MAX:
            self.problem(f"{where}: quote length {len(quote)} outside {QUOTE_MIN}-{QUOTE_MAX}")
        text = self.texts.get(url)
        if text is None:
            self.problem(f"{where}: no snapshot for {url}")
        elif find_span(text, quote) is None:
            self.problem(f"{where}: quote not found in snapshot of {url}")

    def _edge(self, edge: SeedEdge) -> None:
        where = f"edge {edge.edge_id} ({edge.period})"
        if not edge.claims:
            self.problem(f"{where}: no evidence")
        for claim in edge.claims:
            self._claim(where, edge, claim)
        if edge.recorded_at.tzinfo is None or edge.recorded_at > datetime.now(UTC):
            self.problem(f"{where}: recorded_at must carry a time zone and not be in the future")
        if edge.src_id not in self.entity_ids or edge.dst_id not in self.entity_ids:
            self.problem(f"{where}: endpoint outside the universe")
        if edge.edge_id != str(EdgeId(edge.src_id, edge.dst_id, edge.type)):
            self.problem(f"{where}: edge_id does not match src, dst and type")
        if edge.exposure_basis == ExposureBasis.CLASS_PRIOR:
            self._class_prior(where, edge)
        elif edge.exposure_basis == ExposureBasis.DISCLOSED:
            self._disclosed(where, edge)
        else:
            self._derived(where, edge)

    def _claim(self, where: str, edge: SeedEdge, claim: SeedClaim) -> None:
        self._quote(where, claim.doc_url, claim.quote)
        if claim.subject_id != edge.dst_id or claim.object_id != edge.src_id:
            self.problem(f"{where}: claim subject/object do not match dst/src")
        self.rules.check(where, edge, claim)

    def _class_prior(self, where: str, edge: SeedEdge) -> None:
        row = self.priors.row(edge.prior)
        if row is None or row.exposure_mean is None:
            self.problem(f"{where}: class_prior edge without a usable prior row")
            return
        p_exists = edge.p_exists if edge.p_exists is not None else -1.0
        matches = (
            edge.exposure_mean == row.exposure_mean
            and edge.exposure_n_eff == row.exposure_n_eff
            and row.p_exists_min <= p_exists <= row.p_exists_max
        )
        if not matches:
            self.problem(f"{where}: values differ from prior row {row.key}")
        if not edge.inferred or edge.tier.value != "inference":
            self.problem(f"{where}: class_prior edge must be inferred with tier inference")

    def _disclosed(self, where: str, edge: SeedEdge) -> None:
        leads = [c for c in edge.claims if c.slot_kind == SlotKind.EDGE_EXPOSURE]
        if not leads or leads[0].value != edge.exposure_mean:
            self.problem(f"{where}: exposure claim value differs from exposure_mean")
        if edge.prior == ANONYMISED_PRIOR:
            self._anonymised(where, edge)
        elif edge.inferred or edge.prior is not None:
            self.problem(f"{where}: disclosed edge flagged inferred without the anonymised prior")

    def _anonymised(self, where: str, edge: SeedEdge) -> None:
        row = self.priors.row(ANONYMISED_PRIOR)
        p_exists = edge.p_exists if edge.p_exists is not None else -1.0
        if row is None or not row.p_exists_min <= p_exists <= row.p_exists_max:
            self.problem(f"{where}: anonymised customer p_exists outside the prior range")
        if row is not None and edge.exposure_n_eff != row.exposure_n_eff:
            self.problem(f"{where}: anonymised customer n_eff differs from the prior")
        if not edge.inferred or not edge.derivation:
            self.problem(f"{where}: anonymised customer must be inferred and explain the match")
        if not self.rules.name_tie(edge):
            self.problem(f"{where}: anonymised customer needs an edge_exists claim naming it")

    def _derived(self, where: str, edge: SeedEdge) -> None:
        inputs = [c for c in edge.claims if c.value is not None]
        if not edge.derivation or len(inputs) < 2:
            self.problem(f"{where}: derived edge needs a derivation and a claim per input")

    def _edge_ids(self, edges: list[SeedEdge]) -> None:
        current = Counter((e.edge_id, e.recorded_at) for e in edges if e.valid_to is None)
        for (edge_id, recorded_at), count in current.items():
            if count > 1:
                self.problem(
                    f"edge {edge_id} has {count} current versions recorded at "
                    f"{recorded_at.isoformat()}"
                )
        for key, count in Counter(version_key(e) for e in edges).items():
            if count > 1:
                self.problem(f"edge {key[0]} has {count} versions from {key[1]} at {key[2]}")
        self._lock(edges)

    def _lock(self, edges: list[SeedEdge]) -> None:
        locked = read_lock(self.files.root) or []
        self.report.problems += chain_problems(locked, self.lock_head)
        if not locked:
            return
        findings = check_lock(edges, locked)
        self.report.problems += findings.problems
        self.report.unlocked += [
            f"{e.edge_id} ({e.period}, {e.recorded_at.isoformat()})" for e in findings.unlocked
        ]

    def _event(self, event: SeedEvent) -> None:
        where = f"event {event.event_id}"
        self._quote(where, event.source_url, event.quote)
        if event.entity_id is not None and event.entity_id not in self.entity_ids:
            self.problem(f"{where}: entity {event.entity_id} outside the universe")
        expected = FEATURES[event.shock_class]
        if set(event.features) != set(expected) or any(
            event.features[k] not in allowed for k, allowed in expected.items()
        ):
            self.problem(f"{where}: features {event.features} do not match the schema")

    def _event_counts(self, events: list[SeedEvent]) -> None:
        counts = Counter(e.shock_class for e in events)
        for shock_class, minimum in MIN_EVENTS.items():
            if counts[shock_class] < minimum:
                self.problem(f"{counts[shock_class]} {shock_class.value} events; need {minimum}")
        if len({e.event_id for e in events}) != len(events):
            self.problem("duplicate event ids")


def verify_seed(files: SeedFiles, lock_head: str = LOCK_HEAD) -> SeedReport:
    return SeedVerifier(files, lock_head).run()
