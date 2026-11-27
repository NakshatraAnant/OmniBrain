# Architecture overview (as implemented)

```
Browser / PWA (Next.js, :3100) ──/api proxy──▶ FastAPI (:8000) ──▶ PostgreSQL 16 + pgvector (RLS, audit chain)
   ▲ SSE task events                            │        ▲
   │                                            ▼        │ leases / ledger / signals
 Web Push ◀── worker (durable workflows) ◀──────┘   worker processes (task · ingest · playbook)
                     │  governed tool executor ──▶ policy engine (C0–C8) ──▶ approvals / audit / cost
                     ├──▶ sandbox service (:8100, no network) — calculators & python_sandbox
                     ├──▶ connectors (mock adapters; live OAuth clients unverified)
                     └──▶ bridge gateway (:8443 mTLS WS) ◀── outbound daemon on owner's machine
```

## Request → result
1. `POST /v1/tasks` (Idempotency-Key) creates a task and a `task` workflow run; the response includes a plan preview.
2. Worker claims the run (lease). `task_workflow` replays deterministically: `load → run:init → interpret → model:plan → plan:save →
   [plan approval] → tool steps (waves, parallel where independent) → model:draft:1 → verify:1 → [revise → verify:2] → finalise`.
3. Each tool step: contract validation → policy decision → (approval: durable wait on `approval:<id>` signal, expiry signal fails the
   task) → budget → idempotency ledger → execution with timeout → tool_calls + audit + cost.
4. Context assembly order (14.2.8): task contract → policy → scoped memory → retrieved knowledge wrapped as UNTRUSTED data → tool results.
5. Verification: citations (resolve + scope + support), numbers traced to sandbox outputs/sources/instruction, scope leak, policy
   compliance of executed calls, structure, confidence, injection leak, specialist checks; deterministic critic recomputes every
   calculation; live mode adds an independent critic model on a different route.
6. Finalise: deliverable artifact (sha256), decision record (decision intents), memory candidates (owner review), cost and trace.
7. The UI streams `task_events` over SSE (ids are resumable with Last-Event-ID).

## Modules
| Package | Responsibility |
|---|---|
| core | config, DB access with tenant/company scope, migrations, audit chain, vault, object store, task state machine |
| observability | OTel tracing + span store, structured JSON logs with redaction, cost metering and budget enforcement |
| models | ModelClient interface, Anthropic/OpenAI adapters, deterministic mock, routing table with fallback and pricing |
| policy | action classes, permission matrix, rule engine, approvals, kill switch, versioned policies |
| tools | typed contracts, registry, governed executor, calculators, sandbox client, connector framework (OAuth/PKCE, webhooks) |
| retrieval | parsers, structure-aware chunking, embeddings, ingestion/versioning/contradictions, hybrid search + RRF + rerank, citations |
| memory | scoped memory lifecycle, extraction, decisions, prediction ledger + calibration, deletion propagation |
| workflows | durable engine (leases, ledger, signals, compensation) |
| orchestrator | interpretation, routing, planning, synthesis, verification, critic, task workflow |
| specialists | 14 versioned configs + prompts, loader with hashes |
| evals | harness, suites, runner, chaos, evidence-backed levels |

## Isolation
- Tenant: every tenant table has `tenant_id` and an RLS policy; runtime role cannot bypass RLS; transactions set `app.tenant_id`.
- Company: RLS also checks `app.company_scope`; retrieval/memory for a task run with scope = that company only.
- Evaluation tenant: all suites and integration tests write there; the stack worker can be pinned to the owner tenant.
