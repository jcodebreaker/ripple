from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ripple_app.api.deps import Services
from ripple_app.api.models import ErrorBody, ErrorResponse
from ripple_app.api.routes import knowledge, runs, system
from ripple_app.container import Container, build_real_container
from ripple_app.errors import ApiError
from ripple_app.log import configure_logging, get_logger
from ripple_app.runs.manager import RunManager
from ripple_app.runs.store import RunStore
from ripple_contracts.errors import NotFoundError, RippleError, ValidationFailed
from ripple_contracts.settings import Settings

WEB_DIR = Path(__file__).resolve().parents[2] / "web"
HEARTBEAT_S = 15.0
STATUS_CODES = {400: "bad_request", 404: "not_found", 405: "method_not_allowed"}
TRUSTED_HOSTS = ("127.0.0.1", "localhost", "[::1]")

type Builder = Callable[[Settings], Container]


def error_response(status: int, code: str, message: str) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message))
    return JSONResponse(status_code=status, content=body.model_dump())


async def _api_error(_: Request, error: Exception) -> JSONResponse:
    if isinstance(error, ApiError):
        return error_response(error.status, error.code, error.message)
    if isinstance(error, NotFoundError):
        return error_response(404, "not_found", str(error))
    if isinstance(error, ValidationFailed):
        return error_response(400, "invalid", str(error))
    get_logger("ripple_app.api").error("request_failed", error=str(error))
    return error_response(500, "internal_error", "Something went wrong.")


async def _http_error(_: Request, error: Exception) -> JSONResponse:
    status = error.status_code if isinstance(error, HTTPException) else 500
    code = STATUS_CODES.get(status, "http_error")
    return error_response(status, code, "Not found." if status == 404 else code.replace("_", " "))


async def _invalid_request(_: Request, error: Exception) -> JSONResponse:
    detail = error.errors() if isinstance(error, RequestValidationError) else []
    fields = ", ".join(".".join(str(p) for p in item["loc"]) for item in detail)
    return error_response(400, "invalid_request", f"Check these fields: {fields}.")


async def _unexpected(_: Request, error: Exception) -> JSONResponse:
    get_logger("ripple_app.api").error("unhandled_error", error_type=type(error).__name__)
    return error_response(500, "internal_error", "Something went wrong.")


def _lifespan(
    settings: Settings, build: Builder, heartbeat_s: float
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log = get_logger("ripple_app")
        container = build(settings)
        store = RunStore(container.runs_db_path)
        manager = RunManager(store, container.orchestrator, container.research_mode)
        interrupted = manager.recover()
        app.state.services = Services(container, manager, store, heartbeat_s)
        log.info(
            "server_ready",
            fakes=container.uses_fakes,
            mode=container.research_mode.value,
            interrupted=len(interrupted),
        )
        try:
            yield
        finally:
            await manager.shutdown()
            store.close()

    return lifespan


def create_app(
    settings: Settings | None = None,
    build: Builder = build_real_container,
    heartbeat_s: float = HEARTBEAT_S,
) -> FastAPI:
    chosen = settings or Settings()
    configure_logging(chosen)
    app = FastAPI(
        title="Ripple",
        lifespan=_lifespan(chosen, build, heartbeat_s),
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(TRUSTED_HOSTS))
    app.add_exception_handler(RippleError, _api_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected)
    for module in (system, knowledge, runs):
        app.include_router(module.router)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
