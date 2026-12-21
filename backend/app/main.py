import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.context import ContextBuilder
from app.ai.provider import model_from_env
from app.ai.service import AIService
from app.api.ai import router as ai_router
from app.api.audit import router as audit_router
from app.api.dispatcher import router as dispatcher_router
from app.api.routes import router
from app.data.errors import StorageError, WriteConflict
from app.data.factory import build_repositories
from app.hardening import BodyLimit, SecurityHeaders
from app.observability import configure_logging, log_requests
from app.services import simulation as sim
from app.services.dispatcher import DispatcherService
from app.workspaces import Workspace, Workspaces
from app.settings import Settings

log = logging.getLogger("gridsentry")


def create_app(state_path: Path | None = None, settings: Settings | None = None) -> FastAPI:
    """Build the application. Raises StorageError or ConfigError if storage is unreachable or misconfigured."""
    settings = settings or Settings.from_env(state_path=state_path)
    configure_logging(settings)
    docs = {} if settings.enable_docs else dict(docs_url=None, redoc_url=None, openapi_url=None)
    app = FastAPI(title="Samarium API", version="0.3.0", **docs)
    topology_repo, state_repo = build_repositories(settings)
    app.state.settings = settings
    app.state.simulation = sim.SimulationService(topology_repo, state_repo)
    app.state.dispatcher = DispatcherService(app.state.simulation)
    # Registration order is inside-out: the last one added is outermost. From the outside in: CORS, response headers,
    # request size cap, last-resort error handler, the app. Everything that answers (413, 500) therefore carries the CORS
    # and security headers, and the browser can read the message instead of reporting a network failure.
    # Starlette's own 500 handler sits outside every middleware, so it would send a 500 without CORS headers.
    @app.middleware("http")
    async def contain_unexpected_errors(request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:  # noqa: BLE001 - last line of defence; the details are logged, not returned
            log.error("unhandled_error", exc_info=exc)
            return JSONResponse({"detail": "Something went wrong on the server."}, status_code=500)

    app.add_middleware(BodyLimit, limit=settings.max_body_bytes)
    app.add_middleware(SecurityHeaders, hsts=settings.environment == "production")
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["*"], allow_headers=["*"])
    if settings.log_format == "json":
        app.middleware("http")(log_requests)

    def handler(status: int):
        async def handle(_, exc: Exception):
            return JSONResponse({"detail": str(exc)}, status_code=status)
        return handle

    app.add_exception_handler(sim.NotFound, handler(404))
    app.add_exception_handler(sim.Conflict, handler(409))
    app.add_exception_handler(WriteConflict, handler(409))
    app.add_exception_handler(sim.Invalid, handler(422))
    app.add_exception_handler(StorageError, handler(503))

    async def unexpected(_, exc: Exception):
        log.error("unhandled_error", exc_info=exc)
        return JSONResponse({"detail": "Something went wrong on the server."}, status_code=500)
    app.add_exception_handler(Exception, unexpected)

    app.include_router(router)
    app.include_router(dispatcher_router)
    app.include_router(audit_router)
    app.state.ai = AIService(ContextBuilder(app.state.simulation, app.state.dispatcher), model_from_env())
    app.state.workspaces = Workspaces(settings, Workspace(app.state.simulation, app.state.dispatcher, app.state.ai))
    app.include_router(ai_router)

    @app.get("/health")
    def health():
        return {"status": "ok", "storage": settings.storage}

    return app


_app: FastAPI | None = None


def __getattr__(name: str):
    """`uvicorn app.main:app` builds the app on first use, so importing this module needs no storage."""
    global _app
    if name == "app":
        _app = _app or create_app()
        return _app
    raise AttributeError(name)
