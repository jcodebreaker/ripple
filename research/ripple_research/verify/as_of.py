from dataclasses import dataclass
from datetime import date, datetime

from ripple_contracts.models import Document, Evidence, FilingMeta
from ripple_research.state.context import RunContext
from ripple_research.verify.sessions import CLOSE, NEW_YORK

AFTER_AS_OF_CODE = "source_after_as_of"


def close_of(day: date) -> datetime:
    return datetime.combine(day, CLOSE, NEW_YORK)


def moments(document: Document, meta: FilingMeta | None = None) -> list[date | datetime]:
    known: list[date | datetime | None] = [document.published_at]
    if meta is not None:
        known.extend([meta.filed, meta.accepted_at])
    return [m for m in known if m is not None]


@dataclass(frozen=True)
class AsOfCut:
    as_of: date
    strict: bool

    def admits_moment(self, moment: date | datetime) -> bool:
        if isinstance(moment, datetime):
            aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=NEW_YORK)
            return aware <= close_of(self.as_of)
        return moment <= self.as_of

    def refusal(self, document: Document, meta: FilingMeta | None = None) -> str | None:
        known = moments(document, meta)
        url = document.url[:200]
        if not known:
            if self.strict:
                return f"{url} has no date and the question is as of {self.as_of}: not evidence"
            return None
        late = [m for m in known if not self.admits_moment(m)]
        if not late:
            return None
        return (
            f"{url} is dated {late[0].isoformat()}, after the question's as-of moment "
            f"(16:00 New York on {self.as_of})"
        )

    def admits(self, evidence: Evidence) -> bool:
        return self.refusal(evidence.document) is None


def as_of_cut(context: RunContext) -> AsOfCut:
    as_of = context.working_spec().shock.as_of
    return AsOfCut(as_of, as_of < context.run_day())
