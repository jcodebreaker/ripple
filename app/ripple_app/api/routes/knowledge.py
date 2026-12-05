from typing import Annotated

from fastapi import APIRouter, Query

from ripple_app.api.deps import ServicesDep
from ripple_app.api.models import EntityDetail, Excerpt, LedgerView
from ripple_app.errors import ApiError
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import Entity, Evidence

router = APIRouter(prefix="/api")
CONTEXT_CHARS = 400


@router.get("/entities")
async def entities(services: ServicesDep) -> list[Entity]:
    return services.container.kb.list_entities()


@router.get("/entities/{entity_id}")
async def entity(entity_id: str, services: ServicesDep) -> EntityDetail:
    kb = services.container.kb
    found = kb.get_entity(entity_id)
    ids = [e.entity_id for e in kb.list_entities()]
    edges = [e for e in kb.edges_between(ids) if entity_id in (e.src_id, e.dst_id)]
    try:
        state = kb.market_state([entity_id])[0]
    except NotFoundError:
        state = None
    evidence_ids = sorted({k for e in edges for k in e.evidence_ids})
    return EntityDetail(entity=found, state=state, edges=edges, evidence=kb.evidence(evidence_ids))


@router.get("/evidence/{evidence_id}")
async def evidence(evidence_id: str, services: ServicesDep) -> Evidence:
    return services.container.kb.evidence([evidence_id])[0]


@router.get("/documents/{doc_id}/excerpt")
async def excerpt(
    doc_id: str,
    services: ServicesDep,
    start: Annotated[int, Query(ge=0)],
    end: Annotated[int, Query(ge=0)],
) -> Excerpt:
    kb = services.container.kb
    document = kb.document(doc_id)
    text = kb.document_text(doc_id)
    if start > end or end > len(text):
        raise ApiError(400, "bad_span", "That span is outside the document.")
    return Excerpt(
        before=text[max(0, start - CONTEXT_CHARS) : start],
        quote=text[start:end],
        after=text[end : end + CONTEXT_CHARS],
        document=document,
    )


@router.get("/ledger")
async def ledger(
    services: ServicesDep, limit: Annotated[int, Query(ge=1, le=500)] = 50
) -> LedgerView:
    kb = services.container.kb
    return LedgerView(chain_ok=kb.ledger_verify(), entries=kb.ledger_entries(limit))
