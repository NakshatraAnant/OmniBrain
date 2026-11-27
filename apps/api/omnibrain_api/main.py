"""OMNIBRAIN API (FastAPI). Thin routers over domain packages; versioned REST under /v1; OpenAPI at /docs."""

from __future__ import annotations

import asyncio
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from omnibrain.core.config import get_settings
from omnibrain.core.db import dispose_engines, system_tx
from omnibrain.core.errors import OmnibrainError
from omnibrain.observability.logging import configure, get_logger, log, request_id_var
from omnibrain.observability.tracing import init_tracing, tracer
from omnibrain.retrieval.embeddings import get_embedder
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from .routers import (
    approvals,
    auth,
    bridge,
    builder,
    evals,
    governance,
    integrations,
    knowledge,
    memory,
    ops,
    tasks,
    users,
    workspaces,
)

logger = get_logger("omnibrain.api")


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201
    s = get_settings()
    configure(s.log_level)
    init_tracing(f"{s.service_name}-api", s.otel_exporter_endpoint)
    # Load the embedding model off the event loop at startup. Loading it lazily inside a request blocked every other
    # request on this process until the ONNX model was ready (observed: ~80 s stall on the first page after sign-in).
    warm = asyncio.create_task(asyncio.to_thread(get_embedder))
    yield
    warm.cancel()
    await dispose_engines()


app = FastAPI(title="OMNIBRAIN API", version="2.0.0", lifespan=lifespan,
              description="Governed business-intelligence runtime. All tool calls pass through the policy engine.")


@app.middleware("http")
async def context_mw(request: Request, call_next: Any) -> Any:
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    request_id_var.set(rid)
    t0 = time.monotonic()
    with tracer().start_as_current_span(f"{request.method} {request.url.path}") as sp:
        sp.set_attribute("http.method", request.method)
        sp.set_attribute("http.route", request.url.path)
        response = await call_next(request)
        sp.set_attribute("http.status_code", response.status_code)
    ms = int((time.monotonic() - t0) * 1000)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if not request.url.path.startswith(("/docs", "/openapi")):
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    if get_settings().cookie_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if not request.url.path.endswith("/events"):
        log(logger, 20, "request", method=request.method, path=request.url.path, status=response.status_code, ms=ms)
    return response


def _err(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "details": details or {}, "request_id": request_id_var.get()}},
                        status_code=status)


@app.exception_handler(OmnibrainError)
async def omni_error(request: Request, exc: OmnibrainError) -> JSONResponse:
    return _err(exc.status_code, exc.code, exc.message, exc.details)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return _err(400, "validation_error", "request validation failed", {"errors": [
        {"loc": list(e.get("loc", [])), "msg": e.get("msg")} for e in exc.errors()][:20]})


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return _err(exc.status_code, {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error"), str(exc.detail))


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error on %s", request.url.path)
    return _err(500, "internal_error", "an internal error occurred")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "service": "api", "version": "2.0.0"}


@app.get("/ready")
async def ready() -> Any:
    try:
        async with system_tx() as conn:
            v = (await conn.execute(text("SELECT max(version) FROM schema_migrations"))).scalar_one()
        return {"status": "ready", "schema_version": v}
    except Exception as e:  # noqa: BLE001 - readiness reports the failure
        return JSONResponse({"status": "not_ready", "error": type(e).__name__}, status_code=503)


for r in (auth, workspaces, tasks, approvals, knowledge, memory, governance, integrations, ops, builder, users, bridge, evals):
    app.include_router(r.router)
