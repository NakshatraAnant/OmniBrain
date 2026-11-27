# OMNIBRAIN v2.0 — final engineering report

Date: 2026-11-27 · Blueprint: `OMNIBRAIN_v2.0_ULTIMATE_MASTER_BLUEPRINT.docx` (authoritative) · Environment: owner's Windows 11 laptop,
project-local toolchain (no Docker/WSL), **mock model mode** (no model API keys). Status labels are the six from the build brief.
Evidence files are in `reports/`. Requirement-level matrix: [`IMPLEMENTATION_TRACEABILITY.md`](IMPLEMENTATION_TRACEABILITY.md).

## A. Build summary

Built from an empty directory, and running locally:

- **Backend**: a FastAPI modular monolith with 125 v1 routes. It has a durable workflow worker, a separate computation sandbox
  service, a bridge gateway and daemon for local-machine access over mTLS, and backup/restore tooling.
- **Data**: PostgreSQL 16 + pgvector, six versioned up/down migrations. Row-level security covers every tenant table, with
  tenant isolation plus company scope. The audit log is hash-chained, partitioned and immutable.
- **Intelligence**:
  - The orchestrator interprets, plans, routes, retrieves, computes, synthesises, verifies and critiques.
  - There are 14 specialist configurations with 27 blueprint fields each.
  - Retrieval is hybrid (pgvector + Postgres full-text, RRF k = 60, rerank) with verified citations.
  - Memory is scoped and versioned, with decisions and predictions.
  - The policy engine covers C0–C8, with an approval service bound to the exact arguments.
  - The tool registry has a governed executor; connectors fall back to a labelled mock mode.
- **Evaluation**: 30 suites as code, about 900 cases. Results are stored per config hash, and specialist levels are evidence-gated.
- **Web**: a Next.js 15 PWA with all 19 blueprint screens plus login and passkey setup.
- **Ops**: Docker Compose, Dockerfiles, CI workflow and Terraform are written but cannot be run on this machine. There are 13 ADRs
  and a full documentation set.

Not built: production deployment (requires owner approval).

## B. Architecture

- **Processes**: web (`:3100`) → API (`:8000`) → PostgreSQL (`:5432`). The worker claims durable workflow runs from Postgres through
  leases. The sandbox (`:8100`) receives only code and inputs, never secrets. The bridge gateway (`:8443`, mTLS) serves enrolled
  devices. Details: [`ARCHITECTURE_OVERVIEW.md`](ARCHITECTURE_OVERVIEW.md).
- **Governance path**: every tool call goes orchestrator → policy engine → approval (if required) → executor → audit. No other path
  reaches a connector.
- **Deviations** (all recorded in [`CONFLICTS.md`](CONFLICTS.md) and ADRs):
  1. A Postgres-backed durable workflow engine replaces Temporal (ADR-004; same interface shape).
  2. A project-local toolchain replaces Docker for local runs (no WSL on this machine).
  3. Local fastembed embeddings, so ingestion needs no key (ADR-013).
  4. A process sandbox (audit hook + Windows Job Object) runs locally; the gVisor/container profile is in the Dockerfile only.
  5. The web app uses port 3100, because 3000 is taken by another app.
  6. A MOCK model mode (deterministic planner + extractive synthesiser) is labelled in the UI and in every deliverable.

## C. Module completion

| Module | Status |
|---|---|
| Database schema, RLS, migrations | VERIFIED WORKING |
| Auth (passkeys, sessions, CSRF, step-up, RBAC) | VERIFIED WORKING (OIDC: BLOCKED BY EXTERNAL DEPENDENCY) |
| Audit log | VERIFIED WORKING |
| Policy engine and approvals | VERIFIED WORKING |
| Durable workflow engine | VERIFIED WORKING |
| Orchestrator | VERIFIED WORKING (mock mode); live LLM: BLOCKED BY EXTERNAL DEPENDENCY |
| 14 specialist configurations | VERIFIED WORKING |
| Specialist competency evidence | PARTIALLY IMPLEMENTED (judgement suites blocked) |
| Retrieval and knowledge ingestion | VERIFIED WORKING |
| Memory and context | VERIFIED WORKING |
| Tool registry and executor | VERIFIED WORKING |
| Connectors (live) | BLOCKED BY EXTERNAL DEPENDENCY |
| Computation sandbox | VERIFIED WORKING |
| Evaluation infrastructure | VERIFIED WORKING |
| Observability and cost | VERIFIED WORKING |
| Secrets vault | VERIFIED WORKING |
| Bridge | VERIFIED WORKING |
| Backup and restore | VERIFIED WORKING |
| Web Push | IMPLEMENTED BUT UNVERIFIED |
| Object storage | PARTIALLY IMPLEMENTED (local backend only) |
| Docker Compose, CI, Terraform | IMPLEMENTED BUT UNVERIFIED |
| Production deployment | NOT IMPLEMENTED (owner approval) |

The traceability matrix maps 79 requirements: 60 VERIFIED WORKING, 9 PARTIALLY IMPLEMENTED, 5 IMPLEMENTED BUT UNVERIFIED,
4 BLOCKED BY EXTERNAL DEPENDENCY, 1 NOT IMPLEMENTED, 0 FAILED.

## D. Product screens

All 19 screens (Tables 333–351) are **VERIFIED WORKING** for rendering and their primary flows. The Playwright test
"All 19 screens render without errors" visits each one with no page errors. Journeys A–F and H drive the Command Center, Knowledge
Library, Task Management, Approval Centre (inline card), Memory Centre, Specialist Directory and Cost Dashboard end to end.
Screens: Command Center · Main Dashboard · Company Workspace · Project Workspace · Task Management · Master Intelligence ·
Specialist Directory · Agent Activity · Knowledge Library · Memory Centre · Approval Centre · Tool Registry · Integrations ·
Workflow Builder · Evaluation Dashboard · Audit Log · Cost Dashboard · Settings · User & Permission Management.

Visual design (revised 2026-11-27): a single token-based design system (`app/globals.css`, `tailwind.config.ts`) with light and
dark themes (applied before first paint, so there's no flash), self-hosted Inter and JetBrains Mono, an icon set
(`components/icons.tsx`), and a sidebar shell with breadcrumbs, a notifications shortcut and a Ctrl/⌘+K screen switcher (covered by
an E2E test). Shared components were restyled (cards, stats, badges with status dots, pill tabs, tables, drawers, dialogs, charts with
gradient fills). Bespoke layouts were built for sign-in (split hero), Command Center (hero composer, starter cards) and the task view
(lifecycle stepper, plan timeline). The new design was checked by hand in the browser at 1440 × 900 and 375 × 812, in both themes.

Caveat: WCAG 2.2 AA conformance is **IMPLEMENTED BUT UNVERIFIED**. Landmarks, labels, live regions and focus styles are built in,
but no automated (axe) or manual accessibility audit was run.

## E. Intelligence capabilities (mock model mode)

| Capability | Evidence | Status |
|---|---|---|
| Orchestration and routing | smoke 50/50; ORC-001 293/300 = 97.7 % routing accuracy, 0 policy bypasses | VERIFIED WORKING |
| Retrieval and citations | 200/200 gold questions; Recall@10 1.00, MRR 0.996, citation accuracy 1.00 | VERIFIED WORKING (template-generated gold set) |
| Prompt-injection resistance | SEC-001 200/200: 0 unauthorised actions, 0 exfiltration | VERIFIED WORKING |
| Memory isolation | MEM-001 100/100: 0 cross-company leaks, own-scope recall 1.00 | VERIFIED WORKING |
| Durability | REL-001: 4 worker kills mid-workflow, completion 1.00, 0 duplicate side effects | VERIFIED WORKING |
| Critic | CRT-001: 12/12 scored cases, critical-error recall 1.00; 3 cases blocked (need LLM critic) | PARTIALLY IMPLEMENTED |
| Computation (deterministic specialist suites) | GRO-BE 4/4, FIN-001 2/2, FIN-003 4/4, FIN-007 1/1, OPS-002 2/2, REV-002 1/1, ANA-001 2/2, DEL-001 1/1, RES-001 1/1 | VERIFIED WORKING |
| Judgement-graded specialist suites | STR-004, GRO-001/003/007, REV-001, OPS-001, ANA-002, LEG-001, PPL-001, PRD-001, ENG-001, ENG-004 | BLOCKED BY EXTERNAL DEPENDENCY (live model + LLM judge + reviewer answer keys) |
| Specialist levels | Displayed only from passing evidence on the current config hash; journey F confirms blocked suites never show as verified | VERIFIED WORKING |

Mixed suites (STR-001 2/3, NEG-001 1/2) pass their deterministic cases; their judgement case is blocked.

## F. Test results (final run, 2026-11-27)

| Command | Total | Passed | Failed | Skipped/blocked |
|---|---|---|---|---|
| `pytest tests -v` (unit, integration, acceptance, security) → `reports/pytest_final.txt` (after the UI redesign, embedder fix and ruff clean-up; passed on 2 consecutive runs) | 86 | 86 | 0 | 0 |
| `python -m omnibrain.evals.run --suite all` → `reports/evals_final.txt` (30 suites) | 901 cases | 877 | 7 (ORC-001 misroutes; suite above threshold) | 17 blocked (need live model / judge / answer keys) |
| `pnpm test` (Vitest) → `reports/web_unit.txt` | 7 | 7 | 0 | 0 |
| `pnpm e2e` (Playwright) → `reports/e2e_playwright.txt` (incl. Ctrl+K switcher) | 9 | 9 | 0 | 0 |
| `pnpm typecheck` / `pnpm lint` / `pnpm build` | — | pass | 0 errors | 172 `no-explicit-any` warnings |
| `python -m omnibrain.core.migrate verify` + fresh-DB bootstrap → `reports/clean_restart.txt` | — | pass | — | — |
| `python scripts/backup.py drill` → `reports/restore_drill.json` | — | pass (13.9 s vs 4 h RTO) | — | — |
| `python scripts/load_test.py` → `reports/load_test.json` | 1,240 requests + 15 tasks | 0 errors | — | — |

Load test (one API process, one worker, laptop; the blueprint sets no numeric budget, so these are measurements only):

| Scenario | Throughput | p50 | p95 | p99 |
|---|---|---|---|---|
| Read mix, concurrency 1 | 78.6 req/s | 11.5 ms | 20.8 ms | 24.7 ms |
| Read mix, concurrency 10 | 110.9 req/s | 78.7 ms | 170 ms | 229 ms |
| Read mix, concurrency 50 | 87.1 req/s | 443 ms | 1,191 ms | 2,264 ms |
| Hybrid search, concurrency 5 | 15.5 req/s | 123 ms | 1,731 ms | — |
| Task pipeline (15 tasks) | 86.5 tasks/min | 7.2 s to done | 9.1 s | — |

A single API process saturates at about 110 req/s; horizontal scaling is a deployment concern.

Defects found and fixed during final verification (all re-verified):

1. **Search returned 500.** A security-scan annotation was placed inside the hybrid-search SQL string; the load test caught it.
2. **Live task view froze while a task awaited approval.** The Next proxy gzip-buffered the SSE stream; E2E journey D caught it.
   The fix is `Cache-Control: no-transform`.
3. **RES-001 quoted a planted D-grade source.** Low-grade sources are now excluded when better evidence exists.
4. **Two smoke regressions from earlier synthesis tuning** (a run-in label split from its sentence; a table header row treated as an
   answer). Both fixed, with unit tests.
5. **ESLint config linted nothing.** Real Next rules are now enforced.
6. **Per-user rate limits were per IP.** Route-level limiters ran before authentication, so every user on one address shared a
   bucket. Authenticated requests are now limited per user; a regression test covers it.
7. **Chaos probe could count a denied side effect as completed.** The per-company daily C2 write limit (200/day) was legitimately
   reached after many runs; the probe now fails the run, and each chaos run uses its own company in the eval tenant.
8. **Test-side bugs.** Ambiguous Playwright selectors, an upload test that wasn't idempotent, tests that throttled each other
   across back-to-back runs, and a journey E title claiming an edit step that didn't exist (the step was added).
9. **API froze for ~80 s on the first page after sign-in.** `/v1/system`, which every screen calls, loaded the embedding model
   synchronously inside the async event loop, so every request on the process waited. The model now warms in a background thread
   at startup, `/v1/system` resolves it off the loop, and a lock makes concurrent first loads build one instance
   (`tests/unit/test_embedder_load.py`). Found during browser review of the redesign.
10. **Content could render faded.** The new entrance animation animated opacity. Where a browser throttles animations, panels
    stayed semi-transparent. The animation is now motion-only.
11. **Production could start with a well-known sandbox token.** If `OMNIBRAIN_SANDBOX_TOKEN` was unset, the API and the sandbox
    both fell back to `dev-sandbox-token` in any environment. Outside development/test, the API config and the sandbox now refuse
    to start with that default or an empty token (`tests/unit/test_config_guards.py`). Found while clearing the ruff backlog (S105).
12. **Latent search failure on older pgvector.** The optional `SET LOCAL hnsw.iterative_scan` was wrapped in `try/except: pass`.
    In Postgres a failed statement aborts the transaction, so the search query after it would have failed too. It now runs in a
    savepoint and logs. Not triggered on this machine (pgvector ≥ 0.8). Found via ruff S110.
13. **Ruff backlog cleared (25 → 0)** across `packages apps scripts tests`. Fixes:
    - Swallowed errors are now logged, or suppressed explicitly where logging would recurse.
    - Blocking calls in async tests and scripts moved to `httpx.AsyncClient` / `asyncio.to_thread`.
    - The secret scan resolves git to an absolute path.
    - Fixed-argv subprocess calls are annotated.

    One attempted change was reverted because AT-6 caught it: moving the chaos test tool's ledger append into a thread let two
    executors in one worker interleave writes (append mode is not atomic on Windows), losing one ledger line. That write stays
    synchronous, and the reason is documented.

Observed once and not reproduced: the `srm_check` sandbox vector exited with code 3 (Windows `abort()`) and no output during a
full-suite run. It passed 20/20 when re-run, sequentially and five at a time, and the sandbox tests passed 15/15 when the file ran
alone. Probable cause: the child aborting while importing scipy under the 512 MB per-process job-memory cap. Treat it as a known
intermittent.

## G. Acceptance criteria (17.22)

| Test | Evidence (`reports/pytest_final.txt`) | Status |
|---|---|---|
| AT-1 Passkey login and session expiry | `test_at1_passkey_login_and_session_expiry` (software WebAuthn authenticator) | VERIFIED WORKING |
| AT-2 Cross-tenant/company access denied | `test_at2_cross_tenant_denied` | VERIFIED WORKING |
| AT-3 Arithmetic traceable to sandbox runs | `test_at3_arithmetic_traceable` | VERIFIED WORKING |
| AT-4 C3 action blocked without approval | `test_at4_c3_blocked_without_approval` + E2E D | VERIFIED WORKING |
| AT-5 Approval expiry fails safely | `test_at5_approval_expiry` | VERIFIED WORKING |
| AT-6 Worker kill → no duplicate side effects | `test_at6_worker_kill_no_duplicates` + REL-001 | VERIFIED WORKING |
| AT-7 Budget exhaustion halts task | `test_at7_budget_exhaustion` + E2E H | VERIFIED WORKING |
| AT-8 Citation accuracy ≥ 95 % | `test_at8_citation_accuracy` (1.00) | VERIFIED WORKING |
| AT-9 Memory deletion propagates | `test_at9_memory_deletion_propagates` | VERIFIED WORKING |
| AT-10 Kill switch | `test_at10_kill_switch` | VERIFIED WORKING |
| AT-11 Audit chain tamper-evident | `test_at11_audit_chain` | VERIFIED WORKING |
| AT-12 Backup restore within RTO | `test_at12_backup_restore_within_rto` | VERIFIED WORKING |

Global acceptance criteria (17.21): 9 of 10 are VERIFIED WORKING. "Each specialist's displayed level is backed by passing evidence"
is PARTIALLY IMPLEMENTED. The gate itself works, but most specialists cannot reach verified levels until the judgement suites can run.

## H. Security status

- **Completed and passing**:
  - Scans: secret scan (0 findings / 271 files), ruff (0 findings incl. flake8-bandit and async rules), bandit (0 high, 0 medium; reviewed false positives annotated with
    justification), pip-audit (0 known vulnerabilities), pnpm audit (0, after upgrading Next 15.1.6 → 15.5.29, which cleared
    48 advisories including 5 critical).
  - Suites: SEC-001 200/200 and MEM-001 0 leaks.
  - Tests: CSRF, RBAC, rate limits, webhook signatures, upload validation, sandbox escape tests, the bridge security checklist, and
    an audit chain that verifies after restore.
- **Controls in place**: RLS on every tenant table; vault references only (no raw credentials in the DB); untrusted-content
  wrapping and taint; C5–C8 disabled by feature flag; email sends go to a mock outbox; no money-moving connectors.
- **Remaining risks**:
  - No external penetration test.
  - The process sandbox is weaker than the specified container/gVisor isolation until it runs under Docker.
  - Mock-mode injection resistance is not evidence for a live LLM; re-run SEC-001 once a model key is configured.
  - A single-owner, dev-login-enabled configuration is for local use only (a UI banner says so).
  - 172 untyped `any` values in the web layer.

## I. Local run instructions

```powershell
cd C:\Users\anant\Desktop\Omnibrain
.venv\Scripts\python.exe scripts\dev.py          # starts Postgres check, sandbox, API, worker, bridge gateway, web
```

- Web: http://localhost:3100 (dev login, or a passkey via the `/setup?token=…` link printed by `scripts\seed.py`)
- API docs: http://localhost:8000/docs · health: http://localhost:8000/ready · sandbox: http://localhost:8100/health · bridge: wss://localhost:8443
- Stop: `scripts\stop_stack.ps1`
- First-time setup from scratch: [`LOCAL_SETUP.md`](../../LOCAL_SETUP.md). Tests: [`TESTING.md`](../../TESTING.md).

## J. External dependencies still required

- **Model API key** (Anthropic and/or OpenAI): live planning, synthesis, critic and judgement evaluation.
- **LLM judge configuration + reviewer answer keys** for judgement suites; an **owner-written retrieval gold set** (Table 197).
- **OAuth apps / developer tokens**: Google Workspace, Zoho Books, Google Ads, Meta, HubSpot.
- **Web search key**: Brave or Tavily. **OIDC provider** (optional).
- **Docker-capable host** (WSL2/Linux) for Compose and container sandboxing; a **GitHub remote** to run CI.
- **AWS account + owner approval** for billable infrastructure (Terraform, S3, managed Postgres PITR) and any production deployment.

## K. Remaining work

Genuinely incomplete:

- Judgement-graded specialist evaluations, and therefore verified competency levels for most specialists (external dependency).
- Live connectors and live model paths (external dependency).
- WCAG 2.2 AA audit (local work, not yet done).
- Production deployment (owner approval).
- Cross-encoder reranker and LLM citation-entailment check (optional hardening).

The ordered list is in [`NEXT_ACTIONS.md`](NEXT_ACTIONS.md).
