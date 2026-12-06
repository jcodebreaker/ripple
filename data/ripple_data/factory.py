from ripple_contracts.protocols import (
    FilingIndex,
    FilingSource,
    FilingWindow,
    JudgementStore,
    KnowledgeBase,
    ProfileStore,
)
from ripple_contracts.settings import Settings
from ripple_data.kb.store import SqliteKB
from ripple_data.market.prices import StoredReactions
from ripple_data.sources.edgar import EdgarClient


def open_sqlite_kb(settings: Settings) -> SqliteKB:
    kb = SqliteKB(settings.db_path, settings.docs_dir)
    kb.event_store.reactions = StoredReactions(kb.market)
    return kb


def open_kb(settings: Settings) -> KnowledgeBase:
    return open_sqlite_kb(settings)


def open_edgar(settings: Settings) -> EdgarClient:
    kb = SqliteKB(settings.db_path, settings.docs_dir)
    return EdgarClient(settings, kb.documents, on_close=kb.close)


def open_filing_source(settings: Settings) -> FilingSource:
    return open_edgar(settings)


def profile_store(kb: KnowledgeBase) -> ProfileStore | None:
    return kb.profiles if isinstance(kb, SqliteKB) else None


def filing_index(filings: FilingSource) -> FilingIndex | None:
    return filings if isinstance(filings, EdgarClient) else None


def filing_window(filings: FilingSource) -> FilingWindow | None:
    return filings if isinstance(filings, EdgarClient) else None


def judgement_store(kb: KnowledgeBase) -> JudgementStore | None:
    return kb if isinstance(kb, SqliteKB) else None
