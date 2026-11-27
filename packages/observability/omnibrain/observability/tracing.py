"""OpenTelemetry tracing (GenAI-style attributes for model spans) plus a tenant-scoped span store used by the
"show work" trace view. OTLP export is enabled when OMNIBRAIN_OTEL_EXPORTER_ENDPOINT is set (Jaeger/Langfuse/Phoenix)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode

from .logging import get_logger
from .redaction import redact

_log = get_logger("omnibrain.tracing")
_initialised = False


def init_tracing(service_name: str = "omnibrain", endpoint: str | None = None) -> None:
    global _initialised
    if _initialised:
        return
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
    trace.set_tracer_provider(provider)
    _initialised = True


def tracer() -> trace.Tracer:
    if not _initialised:
        init_tracing()
    return trace.get_tracer("omnibrain")


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


@dataclass
class SpanHandle:
    otel: Any
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"

    def set(self, **attrs: Any) -> None:
        for k, v in attrs.items():
            self.attributes[k] = v
            if isinstance(v, (str, int, float, bool)):
                self.otel.set_attribute(k, v)

    def error(self, message: str) -> None:
        self.status = "error"
        self.attributes["error"] = message
        self.otel.set_status(Status(StatusCode.ERROR, message))


@asynccontextmanager
async def span(name: str, kind: str, *, tenant_id: uuid.UUID | str | None = None, company_id: uuid.UUID | str | None = None,
               task_id: uuid.UUID | str | None = None, persist: bool = True, **attributes: Any) -> AsyncIterator[SpanHandle]:
    started = datetime.now(UTC)
    with tracer().start_as_current_span(name) as otel_span:
        handle = SpanHandle(otel_span)
        handle.set(**{"omnibrain.kind": kind, **attributes})
        try:
            yield handle
        except BaseException as e:
            handle.error(f"{type(e).__name__}: {e}"[:500])
            raise
        finally:
            ended = datetime.now(UTC)
            if persist and tenant_id is not None:
                ctx = otel_span.get_span_context()
                parent = getattr(otel_span, "parent", None)
                await _persist(tenant_id, company_id, task_id, format(ctx.trace_id, "032x"), format(ctx.span_id, "016x"),
                               format(parent.span_id, "016x") if parent else None, name, kind, handle, started, ended)


async def _persist(tenant_id: Any, company_id: Any, task_id: Any, trace_id: str, span_id: str, parent: str | None, name: str,
                   kind: str, handle: SpanHandle, started: datetime, ended: datetime) -> None:
    from omnibrain.core.db import jdump, tenant_tx

    try:
        async with tenant_tx(tenant_id) as conn:
            from sqlalchemy import text

            await conn.execute(text(
                "INSERT INTO trace_spans (span_id, tenant_id, company_id, trace_id, parent_span_id, task_id, name, kind, status, "
                "attributes, started_at, ended_at, duration_ms) VALUES (:s,:t,:c,:tr,:p,:task,:n,:k,:st,CAST(:a AS jsonb),:sa,:ea,:d) "
                "ON CONFLICT (span_id) DO NOTHING"),
                {"s": span_id, "t": str(tenant_id), "c": str(company_id) if company_id else None, "tr": trace_id, "p": parent,
                 "task": str(task_id) if task_id else None, "n": name, "k": kind, "st": handle.status,
                 "a": jdump(redact(handle.attributes)), "sa": started, "ea": ended,
                 "d": int((ended - started).total_seconds() * 1000)})
    except Exception:  # noqa: BLE001 - tracing must never break the request; failure is logged, not swallowed silently
        _log.exception("failed to persist span %s", name)
