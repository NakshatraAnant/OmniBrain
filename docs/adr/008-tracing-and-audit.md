# ADR-008: OpenTelemetry tracing + append-only hash-chained audit log
Status: Accepted · 17.2.10, 17.8

## Decision
OTel spans for HTTP, model (GenAI attributes), tool, retrieval and verification; spans are also persisted per task (`trace_spans`) for
the UI's trace view; OTLP export when configured. Audit: `audit_append()` builds a per-tenant SHA-256 chain under an advisory lock;
monthly partitions; UPDATE/DELETE revoked from the app role and blocked by trigger; `verify_chain` recomputes every link (AT-11).
