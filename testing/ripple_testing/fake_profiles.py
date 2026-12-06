from datetime import datetime

from ripple_contracts.errors import NotFoundError
from ripple_contracts.profile import (
    GENESIS_HASH,
    FilingDocumentRef,
    GraphChange,
    ProfileFact,
    ProfileStatus,
    Registrant,
    ReviewItem,
    chain_change,
    chain_valid,
    fact_replaced_by,
    fact_visible,
)


class InMemoryProfileStore:
    def __init__(self) -> None:
        self._facts: list[ProfileFact] = []
        self._changes: list[GraphChange] = []
        self._status: dict[str, ProfileStatus] = {}
        self._seen: dict[str, set[str]] = {}
        self._reviews: dict[str, ReviewItem] = {}

    def upsert_fact(self, fact: ProfileFact) -> ProfileFact:
        for index, stored in enumerate(self._facts):
            if fact_replaced_by(stored, fact):
                self._facts[index] = stored.model_copy(update={"superseded_at": fact.recorded_at})
        self._facts.append(fact)
        return fact

    def facts(self, entity_id: str | None, at: datetime | None = None) -> list[ProfileFact]:
        found = [
            f
            for f in self._facts
            if (entity_id is None or f.entity_id == entity_id) and fact_visible(f, at)
        ]
        return sorted(found, key=lambda f: (f.kind.value, f.key, f.object_key, f.valid_from))

    def fact_history(self, fact_id: str) -> list[ProfileFact]:
        return [f for f in self._facts if f.fact_id == fact_id]

    def append_change(self, change: GraphChange) -> GraphChange:
        prev_hash = self._changes[-1].entry_hash if self._changes else GENESIS_HASH
        chained = chain_change(change, len(self._changes) + 1, prev_hash)
        self._changes.append(chained)
        return chained

    def changes(self, subject_id: str | None = None) -> list[GraphChange]:
        return [c for c in self._changes if subject_id is None or c.subject_id == subject_id]

    def verify_changes(self) -> bool:
        return chain_valid(self._changes)

    def status(self, entity_id: str) -> ProfileStatus | None:
        return self._status.get(entity_id)

    def set_status(self, status: ProfileStatus) -> None:
        self._status[status.entity_id] = status

    def mark_filing_seen(self, entity_id: str, accession: str, at: datetime) -> None:
        self._seen.setdefault(entity_id, set()).add(accession)

    def seen_filings(self, entity_id: str) -> set[str]:
        return set(self._seen.get(entity_id, set()))

    def add_review(self, item: ReviewItem) -> None:
        self._reviews.setdefault(item.item_id, item)

    def reviews(self) -> list[ReviewItem]:
        return sorted(self._reviews.values(), key=lambda r: (r.created_at, r.item_id))


class FakeFilingIndex:
    def __init__(
        self,
        registrants: dict[str, Registrant],
        documents: dict[str, list[FilingDocumentRef]],
    ) -> None:
        self.registrants = dict(registrants)
        self.documents = dict(documents)
        self.calls = 0

    async def registrant(self, cik: str) -> Registrant:
        self.calls += 1
        if cik not in self.registrants:
            raise NotFoundError(f"no fake registrant {cik}")
        return self.registrants[cik]

    async def filing_documents(self, url: str) -> list[FilingDocumentRef]:
        self.calls += 1
        return list(self.documents.get(url, []))
