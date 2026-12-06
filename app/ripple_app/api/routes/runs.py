from typing import Annotated

from anyio import to_thread
from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse

from ripple_app.api.deps import Services, ServicesDep
from ripple_app.api.models import RunCreate, RunCreated
from ripple_app.api.sse import event_stream, resume_point
from ripple_app.errors import ApiError
from ripple_app.runs.ids import parse_count, spec_version_of
from ripple_app.view.judgements import RunJudgements, run_judgements
from ripple_app.view.provenance import provenance
from ripple_contracts.errors import NotFoundError
from ripple_contracts.models import RunSummary, SimSnapshot, Snapshot, ValueProvenance

router = APIRouter(prefix="/api/runs")
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
BAD_VERSION = "Version must be a number or 'latest'."


def _digits(raw: str | None, code: str, message: str) -> int | None:
    if raw is None:
        return None
    parsed = parse_count(raw)
    if parsed is None:
        raise ApiError(400, code, message)
    return parsed


def after_param(after: Annotated[str | None, Query()] = None) -> int | None:
    return _digits(after, "invalid_request", "after must be a sequence number (digits only).")


def version_param(version: Annotated[str | None, Query()] = None) -> int | None:
    return _digits(version, "bad_version", BAD_VERSION)


def _version(raw: str) -> int | None:
    return None if raw == "latest" else _digits(raw, "bad_version", BAD_VERSION)


def _logged_snapshot(services: Services, run_id: str, version: int | None) -> Snapshot:
    event = services.store.snapshot_event(run_id, version)
    if event is None or not isinstance(event.event, SimSnapshot):
        raise NotFoundError(f"run {run_id} has no snapshot {version}")
    return event.event.snapshot


def find_snapshot(services: Services, run_id: str, version: int | None) -> Snapshot:
    services.store.get_run(run_id)
    try:
        return services.container.kb.load_snapshot(run_id, version)
    except NotFoundError:
        return _logged_snapshot(services, run_id, version)


@router.post("", status_code=202)
async def create_run(body: RunCreate, services: ServicesDep) -> RunCreated:
    run = services.runs.start(body.question, body.parent_run_id, dict(body.assumption_overrides))
    return RunCreated(run_id=run.run_id)


@router.get("")
async def list_runs(
    services: ServicesDep, limit: Annotated[int, Query(ge=1, le=200)] = 20
) -> list[RunSummary]:
    return [services.runs.visible(run) for run in services.store.list_runs(limit)]


@router.get("/{run_id}")
async def get_run(run_id: str, services: ServicesDep) -> RunSummary:
    return services.runs.visible(services.store.get_run(run_id))


@router.get("/{run_id}/events")
async def run_events(
    run_id: str,
    services: ServicesDep,
    after: Annotated[int | None, Depends(after_param)],
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    services.store.get_run(run_id)
    stream = event_stream(
        services.runs,
        services.store,
        run_id,
        resume_point(last_event_id, after),
        services.heartbeat_s,
    )
    return StreamingResponse(stream, media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/{run_id}/snapshots/{version}")
async def snapshot(run_id: str, version: str, services: ServicesDep) -> Snapshot:
    return find_snapshot(services, run_id, _version(version))


@router.get("/{run_id}/values/{value_id:path}")
async def value(
    run_id: str,
    value_id: str,
    services: ServicesDep,
    version: Annotated[int | None, Depends(version_param)],
) -> ValueProvenance:
    container = services.container
    current = find_snapshot(services, run_id, version)
    spec = container.kb.load_spec(run_id, spec_version_of(current.spec_id))
    return provenance(spec, current, value_id, container.kb)


@router.get("/{run_id}/judgements")
async def judgements(run_id: str, services: ServicesDep) -> RunJudgements:
    services.store.get_run(run_id)
    events = await to_thread.run_sync(services.store.events_after, run_id, 0)
    return run_judgements(run_id, events, services.container.kb)
