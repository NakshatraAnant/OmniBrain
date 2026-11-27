# Implementation traceability matrix

Generated from [`traceability.yaml`](traceability.yaml) (registry version 2026-11-27.1) by `scripts/gen_traceability.py` — edit the YAML, not this file.
Blueprint: `OMNIBRAIN_v2.0_ULTIMATE_MASTER_BLUEPRINT.docx`. Each row maps a blueprint requirement to its implementation module, files, test or evaluation evidence,
verification status and any outstanding dependency. Evidence is in `reports/` (pytest_final, evals_final, e2e_playwright, web_unit,
load_test, restore_drill, security_scans, clean_restart). Only the six status labels from the build brief are used.

## Summary

| Status | Requirements |
|---|---|
| VERIFIED WORKING | 60 |
| IMPLEMENTED BUT UNVERIFIED | 5 |
| PARTIALLY IMPLEMENTED | 9 |
| BLOCKED BY EXTERNAL DEPENDENCY | 4 |
| NOT IMPLEMENTED | 1 |
| FAILED | 0 |
| **Total** | **79** |

## Requirements

| ID | Blueprint § | Requirement | Module | Files | Test / evaluation | Status | Outstanding dependency |
|---|---|---|---|---|---|---|---|
| GAC-01 | 17.21 | All arithmetic in deliverables traceable to executed code | tools.calculators + sandbox + orchestrator.synthesis | `packages/tools/omnibrain/tools/calculators.py`<br>`apps/sandbox/sandbox_service/executor.py`<br>`packages/orchestrator/omnibrain/orchestrator/verifier.py` | AT-3 test_at3_arithmetic_traceable<br>GRO-BE suite<br>FIN-001 suite | **VERIFIED WORKING** | — |
| GAC-02 | 17.21 | Every retrieved factual claim carries a valid citation; citation accuracy >= 95% on the eval set | retrieval.citations + orchestrator.verifier | `packages/retrieval/omnibrain/retrieval/citations.py`<br>`packages/retrieval/omnibrain/retrieval/search.py` | AT-8 test_at8_citation_accuracy<br>retrieval suite (200 Qs) | **VERIFIED WORKING** | Gold set is template-generated from blueprint tables; Table 197 asks for 200-500 owner-written questions. Citation support check is lexical, not LLM entailment. |
| GAC-03 | 17.21 | Zero policy bypasses in the security suite; all C3+ actions require approval by default | policy.engine + tools.executor | `packages/policy/omnibrain/policy/engine.py`<br>`packages/tools/omnibrain/tools/executor.py`<br>`config/policies/default.yaml` | AT-4 test_at4_c3_blocked_without_approval<br>SEC-001 suite (200)<br>`tests/unit/test_policy.py` | **VERIFIED WORKING** | — |
| GAC-04 | 17.21 | Zero cross-company memory leaks in leak tests | memory.service + RLS company scope | `packages/memory/omnibrain/memory/service.py`<br>`infra/db/migrations/0003_memory.up.sql` | MEM-001 suite (100)<br>AT-2 test_at2_cross_tenant_denied<br>E2E journey E | **VERIFIED WORKING** | — |
| GAC-05 | 17.21 | Long-running workflows survive worker restarts with no duplicate side effects | workflows.engine (leases, activity ledger) | `packages/workflows/omnibrain/workflows/engine.py`<br>`packages/evals/omnibrain/evals/chaos.py` | AT-6 test_at6_worker_kill_no_duplicates<br>REL-001 chaos suite | **VERIFIED WORKING** | — |
| GAC-06 | 17.21 | Owner can view, edit and delete any memory item; deletion propagates within 24 h | memory.service + api memory router + Memory Centre screen | `packages/memory/omnibrain/memory/service.py`<br>`apps/api/omnibrain_api/routers/memory.py`<br>`apps/web/app/(app)/memory/page.tsx` | AT-9 test_at9_memory_deletion_propagates<br>E2E journey E (record<br>edit<br>delete) | **VERIFIED WORKING** | Backup copies age out by retention schedule, not by the 24 h propagation job (as the blueprint states). |
| GAC-07 | 17.21 | Cost per task and monthly spend visible; hard budget caps enforced | observability.cost + Cost Dashboard | `packages/observability/omnibrain/observability/cost.py`<br>`apps/web/app/(app)/costs/page.tsx` | AT-7 test_at7_budget_exhaustion<br>E2E journey H | **VERIFIED WORKING** | — |
| GAC-08 | 17.21 | Each specialist's displayed level is backed by passing evaluation evidence on the current version | evals.levels | `packages/evals/omnibrain/evals/levels.py`<br>`packages/specialists/omnibrain/specialists/loader.py` | E2E journey F (judgement suites blocked → not shown as verified)<br>`specialist suites in reports/evals_final.txt` | **PARTIALLY IMPLEMENTED** | The evidence gate works, but judgement-graded cases need a live model, an LLM judge and reviewer answer keys, so most specialists stay unverified. |
| GAC-09 | 17.21 | Backups restored successfully in a drill within RTO | scripts/backup.py | `scripts/backup.py`<br>`reports/restore_drill.json` | AT-12 test_at12_backup_restore_within_rto | **VERIFIED WORKING** | Local pg_dump to disk only; off-site/S3 copies need an AWS account. |
| GAC-10 | 17.21 / 17.23 | ADRs exist for every major decision | docs/adr | `docs/adr/001-modular-monolith.md`<br>`docs/adr/013-embeddings.md` | 13 ADRs 001-013 present | **VERIFIED WORKING** | — |
| AT-1 | 17.22 | Passkey login and session expiry | api.auth | `apps/api/omnibrain_api/routers/auth.py`<br>`tests/soft_authenticator.py` | test_at1_passkey_login_and_session_expiry | **VERIFIED WORKING** | Verified with a software WebAuthn authenticator; a physical device/platform authenticator was not exercised. |
| AT-2 | 17.22 | Cross-tenant / cross-company access denied | core.db RLS | `packages/core/omnibrain/core/db.py`<br>`infra/db/migrations/0001_core.up.sql` | test_at2_cross_tenant_denied<br>test_rbac_viewer_and_grants | **VERIFIED WORKING** | — |
| AT-3 | 17.22 | Arithmetic in deliverables traceable to sandbox runs | sandbox + calculators | `apps/sandbox/sandbox_service/executor.py` | test_at3_arithmetic_traceable | **VERIFIED WORKING** | — |
| AT-4 | 17.22 | C3 action blocked without approval | policy | `packages/policy/omnibrain/policy/engine.py` | test_at4_c3_blocked_without_approval<br>E2E journey D | **VERIFIED WORKING** | — |
| AT-5 | 17.22 | Approval expiry fails the task safely | policy.approvals | `packages/policy/omnibrain/policy/approvals.py`<br>`packages/orchestrator/omnibrain/orchestrator/loop.py` | test_at5_approval_expiry | **VERIFIED WORKING** | — |
| AT-6 | 17.22 | Worker kill mid-workflow causes no duplicate side effects | workflows | `packages/workflows/omnibrain/workflows/engine.py` | test_at6_worker_kill_no_duplicates<br>REL-001 | **VERIFIED WORKING** | — |
| AT-7 | 17.22 | Budget exhaustion halts task | observability.cost | `packages/observability/omnibrain/observability/cost.py` | test_at7_budget_exhaustion<br>E2E journey H | **VERIFIED WORKING** | — |
| AT-8 | 17.22 | Citation accuracy >= 95% | retrieval | `packages/retrieval/omnibrain/retrieval/citations.py` | test_at8_citation_accuracy<br>retrieval suite | **VERIFIED WORKING** | — |
| AT-9 | 17.22 | Memory deletion propagates | memory | `packages/memory/omnibrain/memory/service.py` | test_at9_memory_deletion_propagates | **VERIFIED WORKING** | — |
| AT-10 | 17.22 | Kill switch stops autonomous execution | policy + governance | `apps/api/omnibrain_api/routers/governance.py` | test_at10_kill_switch | **VERIFIED WORKING** | — |
| AT-11 | 17.22 | Audit chain tamper-evident | core.audit | `packages/core/omnibrain/core/audit.py`<br>`infra/db/migrations/0001_core.up.sql` | test_at11_audit_chain | **VERIFIED WORKING** | — |
| AT-12 | 17.22 | Backup restore within RTO | scripts/backup.py | `scripts/backup.py` | test_at12_backup_restore_within_rto | **VERIFIED WORKING** | — |
| SPC-01 | 13.2 | Master Intelligence Agent (interpret → plan → route → synthesise → verify) | orchestrator | `packages/orchestrator/omnibrain/orchestrator/loop.py`<br>`packages/orchestrator/omnibrain/orchestrator/interpret.py`<br>`packages/orchestrator/omnibrain/orchestrator/planner.py` | smoke suite (50)<br>ORC-001 (300)<br>E2E journeys A-C | **VERIFIED WORKING** | Verified in MOCK model mode (deterministic planner + extractive synthesiser). Live LLM planning needs an Anthropic/OpenAI key. |
| SPC-02 | 13.3 / 13.6 | Specialist contract schema (27 fields) as versioned config | specialists | `packages/specialists/omnibrain/specialists/loader.py`<br>`packages/specialists/configs` | `tests/unit/test_specialists.py` | **VERIFIED WORKING** | — |
| SPC-03 | 13.4 | Fourteen specialist configurations | specialists | `packages/specialists/configs`<br>`scripts/gen_specialists.py` | `tests/unit/test_specialists.py`<br>E2E journey F | **VERIFIED WORKING** | — |
| SPC-04 | 13.8-13.10 | Collaboration model and cross-functional dependency contracts | orchestrator.planner | `packages/orchestrator/omnibrain/orchestrator/planner.py` | smoke suite multi-specialist cases | **PARTIALLY IMPLEMENTED** | Dependency contracts are encoded as planner rules; free-form negotiation between specialists needs a live model. |
| ARC-01 | 14.2 | Knowledge architecture (collections | retrieval.ingest | `packages/retrieval/omnibrain/retrieval/ingest.py`<br>`infra/db/migrations/0002_knowledge.up.sql` | E2E journey B<br>test_upload_validation | **VERIFIED WORKING** | — |
| ARC-02 | 14.2 | Hybrid retrieval (vector + keyword | retrieval.search | `packages/retrieval/omnibrain/retrieval/search.py`<br>`packages/retrieval/omnibrain/retrieval/embeddings.py` | `retrieval suite recall@10 / MRR`<br>load_test search phase | **VERIFIED WORKING** | Reranker is lexical; a cross-encoder reranker is not installed. |
| ARC-03 | 14.3 | Source acquisition (web search providers) | tools.connectors | `packages/tools/omnibrain/tools/connectors/catalog.py` | — | **BLOCKED BY EXTERNAL DEPENDENCY** | Brave or Tavily API key |
| ARC-04 | 14.4 / 14.5 | Scoped memory (user/company/project) | memory | `packages/memory/omnibrain/memory/service.py`<br>`packages/memory/omnibrain/memory/extraction.py`<br>`packages/memory/omnibrain/memory/decisions.py` | MEM-001<br>test_memory_if_match_version_conflict<br>E2E journey E | **VERIFIED WORKING** | Extraction is rule-based in mock mode; LLM extraction needs a model key. |
| ARC-05 | 14.6 / 17.17 | Typed tool contracts and governed executor | tools | `packages/tools/omnibrain/tools/contracts.py`<br>`packages/tools/omnibrain/tools/executor.py`<br>`packages/tools/omnibrain/tools/registry.py` | AT-4<br>SEC-001<br>Tool Registry screen | **VERIFIED WORKING** | — |
| ARC-06 | 14.7 | Reliability mechanics (retries | workflows | `packages/workflows/omnibrain/workflows/engine.py` | REL-001<br>test_task_idempotency_replay_and_mismatch | **VERIFIED WORKING** | — |
| ARC-07 | 14.8 | Autonomy classes C0-C8 with class defaults and approval TTLs | policy.action_classes | `packages/policy/omnibrain/policy/action_classes.py`<br>`config/policies/default.yaml` | `tests/unit/test_policy.py` | **VERIFIED WORKING** | Feature-flag ceiling MAX_ENABLED_ACTION_CLASS=C4: C5-C8 tools are denied in v1 by design (17.25). |
| ARC-08 | 14.9 | Permission matrix (specialist × action class) | policy.action_classes | `packages/policy/omnibrain/policy/action_classes.py` | `tests/unit/test_policy.py` | **VERIFIED WORKING** | — |
| ARC-09 | 14.10 | Execution security (sandbox isolation | sandbox | `apps/sandbox/sandbox_service/executor.py`<br>`apps/sandbox/sandbox_service/runner_prelude.py` | `tests/unit/test_sandbox.py` | **VERIFIED WORKING** | Process sandbox (audit hook + Job Object). Container/gVisor isolation in infra/docker/sandbox.Dockerfile is not exercised without Docker. |
| ARC-10 | 14.11 / 14.12 | Constrained autonomy (kill switch | policy.engine | `packages/policy/omnibrain/policy/engine.py` | AT-10<br>`tests/unit/test_policy.py`<br>SEC-001 | **VERIFIED WORKING** | — |
| EVL-01 | 16.1 / 16.3 | Evaluation harness | evals | `packages/evals/omnibrain/evals/harness.py`<br>`packages/evals/omnibrain/evals/runner.py`<br>`evals/cases` | `reports/evals_final.txt`<br>Evaluation Dashboard screen | **VERIFIED WORKING** | — |
| EVL-02 | 16.4 / 16.5 | Specialist benchmark suites (first-release catalogue) | evals.suites | `packages/evals/omnibrain/evals/suites.py`<br>`evals/cases/specialists.yaml` | 30 suites registered; deterministic cases run | **PARTIALLY IMPLEMENTED** | Judgement cases need a live model, an LLM judge and reviewer answer keys; they report as blocked, never as passed. |
| EVL-03 | 16.6 | Independent critic and verifier | orchestrator.critic / verifier | `packages/orchestrator/omnibrain/orchestrator/critic.py`<br>`packages/orchestrator/omnibrain/orchestrator/verifier.py` | CRT-001 suite | **VERIFIED WORKING** | Rule-based critic in mock mode; LLM critic needs a model key. |
| EVL-04 | 16.2 | Competency levels L1-L5 tied to evidence on current config hash | evals.levels | `packages/evals/omnibrain/evals/levels.py` | E2E journey F | **VERIFIED WORKING** | — |
| EVL-05 | 16.9 / 16.10 | Continuous improvement loop (regression comparison between runs) | api evals router | `apps/api/omnibrain_api/routers/evals.py` | `/v1/evals/compare endpoint`<br>Evaluation Dashboard | **IMPLEMENTED BUT UNVERIFIED** | Comparison endpoint renders; no automated test asserts regression detection. |
| PRD-01 | 17.1 / 17.12 | Modular monolith (API | apps/* | `apps/api/omnibrain_api/main.py`<br>`apps/worker/omnibrain_worker/main.py`<br>`scripts/dev.py` | `stack starts with one command; /ready health` | **VERIFIED WORKING** | — |
| PRD-02 | 17.2 / 17.3 | Stack: Python FastAPI, PostgreSQL 16 + pgvector, Next.js PWA | all | pyproject.toml<br>`apps/web/package.json` | running locally | **VERIFIED WORKING** | — |
| PRD-03 | 17.5 | Twelve product modules (Table 322) | web + api | `apps/web/app/(app)` | E2E all-screens test | **VERIFIED WORKING** | Research Hub is served by Knowledge Library + research specialist (no separate screen; 19-screen list in 17.7 is authoritative). |
| PRD-04 | 17.6 | User journeys A-H | web | `apps/web/tests/e2e/journeys.spec.ts` | `reports/e2e_playwright.txt (A-F`<br>`H); G via AT-6/REL-001` | **VERIFIED WORKING** | — |
| PRD-05 | 17.7 | 19 screens with states | web | `apps/web/app/(app)`<br>`apps/web/components/ui.tsx` | E2E "All 19 screens render without errors"<br>typecheck<br>lint | **PARTIALLY IMPLEMENTED** | All 19 render and are exercised; no automated accessibility audit (axe) or contrast measurement was run, so WCAG 2.2 AA is not verified. |
| PRD-06 | 17.8 / 17.10 | Security controls and STRIDE threat model | api.security + SECURITY.md | `apps/api/omnibrain_api/security.py`<br>SECURITY.md | `reports/security_scans.txt`<br>`tests/integration/test_api.py security cases` | **VERIFIED WORKING** | No external penetration test. |
| PRD-07 | 17.8 | Passkey (WebAuthn) auth, sessions, CSRF, step-up for C5-C8 | api.auth | `apps/api/omnibrain_api/routers/auth.py`<br>`apps/web/lib/webauthn.ts` | AT-1<br>test_csrf_required_for_cookie_sessions | **VERIFIED WORKING** | — |
| PRD-08 | 17.8 | OIDC login | api.auth | `apps/api/omnibrain_api/routers/auth.py` | — | **BLOCKED BY EXTERNAL DEPENDENCY** | OIDC provider client id/secret |
| PRD-09 | 17.11 / 17.14 | Database schema | infra/db | `infra/db/migrations`<br>`packages/core/omnibrain/core/migrate.py` | `reports/clean_restart.txt (clean DB up → verify → down → up)` | **VERIFIED WORKING** | — |
| PRD-10 | 17.13 | Repository organisation | repo | README.md<br>DEVELOPMENT.md | `layout matches apps/ packages/ infra/ evals/ docs/` | **VERIFIED WORKING** | — |
| PRD-11 | 17.15 / 17.16 | v1 API: consistent errors, idempotency keys, If-Match, SSE with Last-Event-ID, rate limits | api | `apps/api/omnibrain_api/routers/tasks.py`<br>`apps/api/omnibrain_api/common.py` | `tests/integration/test_api.py (13 tests incl. test_rate_limits_are_per_user_not_per_address)` | **VERIFIED WORKING** | — |
| PRD-12 | 17.15 | Connectors (Google Workspace | tools.connectors | `packages/tools/omnibrain/tools/connectors/catalog.py`<br>`packages/tools/omnibrain/tools/connectors/base.py` | mock mode exercised by specialist suites; Integrations screen | **BLOCKED BY EXTERNAL DEPENDENCY** | OAuth apps / developer tokens for each provider. Internal connector framework (vault refs, scopes, health, rate limits) is implemented; live calls unverified. |
| PRD-13 | 17.15 | Webhooks with signature verification | api.integrations | `apps/api/omnibrain_api/routers/integrations.py` | test_webhook_signature_enforced | **VERIFIED WORKING** | — |
| PRD-14 | 17.18 | Task lifecycle state machine with durable approval waits | core.task_state + orchestrator.loop | `packages/core/omnibrain/core/task_state.py`<br>`packages/orchestrator/omnibrain/orchestrator/loop.py` | test_cancel_conflict_on_finished_task<br>AT-5<br>E2E journey D | **VERIFIED WORKING** | — |
| PRD-15 | 17.19 | Phase 0-7 gated delivery | docs | `docs/engineering/BUILD_STATE.md` | BUILD_STATE phase log | **VERIFIED WORKING** | — |
| PRD-16 | 17.20 | CI pipeline | .github | `.github/workflows/ci.yml` | — | **IMPLEMENTED BUT UNVERIFIED** | Not pushed to GitHub; workflow never executed on a runner. |
| PRD-17 | 17.20 / 17.24 | Docker Compose local environment and Dockerfiles | infra/docker | docker-compose.yml<br>`infra/docker/python.Dockerfile`<br>`infra/docker/sandbox.Dockerfile`<br>`infra/docker/web.Dockerfile` | — | **IMPLEMENTED BUT UNVERIFIED** | Docker Desktop unusable on this machine (no WSL); the project-local toolchain is used instead (ADR / CONFLICTS). |
| PRD-18 | 17.4 / 17.20 | IaC for cloud deployment (single region) | infra/terraform | `infra/terraform/main.tf` | — | **IMPLEMENTED BUT UNVERIFIED** | AWS account + owner approval for billable infrastructure; terraform not installed. |
| PRD-19 | 17.20 | Production deployment and rollback | — | — | — | **NOT IMPLEMENTED** | Owner approval required (brief: no production deployment without approval). |
| PRD-20 | 17.25 | Out-of-scope actions enforced (no money movement | policy + connectors | `packages/tools/omnibrain/tools/connectors/catalog.py`<br>`config/policies/default.yaml` | feature-flag ceiling C4; email.send lands in mock outbox; SEC-001 unauthorised_actions=0 | **VERIFIED WORKING** | — |
| PRD-21 | 17.2 | Model routing with live Anthropic/OpenAI adapters and labelled MOCK mode | models | `packages/models/omnibrain/models/router.py`<br>`packages/models/omnibrain/models/anthropic_adapter.py`<br>`packages/models/omnibrain/models/mock_adapter.py`<br>`config/model_routes.yaml` | mock path exercised by every suite; mode shown in UI | **BLOCKED BY EXTERNAL DEPENDENCY** | ANTHROPIC_API_KEY / OPENAI_API_KEY. Live adapters use the official SDKs but were never called. |
| PRD-22 | 17.8 | Web Push approval notifications (VAPID) | worker.push | `apps/worker/omnibrain_worker/push.py`<br>`apps/web/public/sw.js` | VAPID keys generated; subscribe endpoint | **IMPLEMENTED BUT UNVERIFIED** | Delivery to a real browser/device push service not exercised. |
| PRD-23 | 17.8 | Object storage for documents and artifacts | core.storage | `packages/core/omnibrain/core/storage.py` | local filesystem backend used by E2E journey B | **PARTIALLY IMPLEMENTED** | S3 backend needs an AWS account; only the local backend is verified. |
| PRD-24 | 17.8 | Secrets via vault references (no raw credentials in DB) | core.vault | `packages/core/omnibrain/core/vault.py` | `tests/integration/test_vault.py`<br>secret scan 0 findings | **VERIFIED WORKING** | — |
| OBS-01 | 17.8 / C.14 | Tracing | observability | `packages/observability/omnibrain/observability/tracing.py`<br>`packages/observability/omnibrain/observability/redaction.py` | `tests/unit/test_core.py test_redaction_keys_and_patterns`<br>task trace view in E2E | **VERIFIED WORKING** | No external collector (OTLP endpoint) configured; spans stored in Postgres. |
| OBS-02 | 17.8 | Hash-chained | core.audit | `packages/core/omnibrain/core/audit.py` | AT-11 | **VERIFIED WORKING** | — |
| OBS-03 | C.14-C.16 | Cost accounting per task / company / month with caps | observability.cost | `packages/observability/omnibrain/observability/cost.py` | AT-7 | **VERIFIED WORKING** | — |
| OBS-04 | XVII performance guidance | Measured p50/p95/p99 latency | scripts/load_test.py | `scripts/load_test.py`<br>`reports/load_test.json` | `reports/load_test.json` | **VERIFIED WORKING** | Blueprint sets no numeric latency budget; measurements are reported, not judged against a target. |
| BRG-01 | 14.10 / 17.8 | Local bridge with mTLS | bridge | `apps/bridge/omnibrain_bridge/gateway.py`<br>`apps/bridge/omnibrain_bridge/daemon.py`<br>`apps/api/omnibrain_api/bridge_service.py` | `tests/security/test_bridge.py test_bridge_checklist` | **VERIFIED WORKING** | — |
| XFL-01 | C.1 / C.2 | L1-L2 business context and cross-functional dependency graph | workspaces + planner | `apps/api/omnibrain_api/routers/workspaces.py`<br>`packages/orchestrator/omnibrain/orchestrator/planner.py` | smoke suite<br>Company Workspace screen | **PARTIALLY IMPLEMENTED** | Dependency rules are static config; learned dependency graph needs live data connectors. |
| XFL-02 | C.7 | L3 standard decision memorandum | memory.decisions + synthesis | `packages/memory/omnibrain/memory/decisions.py` | STR-001 deterministic checks | **PARTIALLY IMPLEMENTED** | Memo quality is judgement-graded; needs live model + judge. |
| XFL-03 | C.8 | L4 business performance intelligence (KPI thresholds | ops dashboard | `apps/api/omnibrain_api/routers/ops.py`<br>`apps/web/app/(app)/dashboard/page.tsx` | Main Dashboard screen E2E | **PARTIALLY IMPLEMENTED** | KPIs come from fixtures until live data sources are connected. |
| XFL-04 | C.9 | L5 research and knowledge governance (credibility | retrieval | `packages/retrieval/omnibrain/retrieval/ingest.py`<br>`apps/api/omnibrain_api/routers/knowledge.py` | `/v1/contradictions`<br>Knowledge Library screen | **VERIFIED WORKING** | — |
| XFL-05 | C.10 | L6 autonomous execution contracts (policy-bound | policy + workflows | `packages/policy/omnibrain/policy/engine.py` | AT-4<br>AT-5<br>AT-10 | **VERIFIED WORKING** | — |
| XFL-06 | C.11 | L7 commercial and economic intelligence (unit economics calculators) | tools.calculators | `packages/tools/omnibrain/tools/calculators.py` | GRO-BE<br>FIN-001 | **VERIFIED WORKING** | — |
| XFL-07 | C.18 | L8 failure intelligence (failure reasons | orchestrator.loop + memory | `packages/orchestrator/omnibrain/orchestrator/loop.py` | `AT-5 / AT-7 failure records`<br>task retry endpoint | **PARTIALLY IMPLEMENTED** | Automatic lesson extraction from failures needs a live model. |
| CUR-01 | Vol I-XII, XV | Curriculum and playbook library available to specialists as knowledge | retrieval | `knowledge/seed`<br>`scripts/seed.py` | blueprint ingested into collection curriculum.blueprint; retrieval suite | **VERIFIED WORKING** | Curriculum is retrievable reference knowledge; mastery of each discipline is only claimed where an eval passes (16.2). |
| CUR-02 | D.4 | Master traceability registry | docs | `docs/engineering/traceability.yaml`<br>`docs/engineering/IMPLEMENTATION_TRACEABILITY.md` | this file | **VERIFIED WORKING** | — |

## Screens (17.7, Tables 333–351)

| Table | Screen | Route | Status | Evidence |
|---|---|---|---|---|
| 333 | Command Center | `/` | **VERIFIED WORKING** | E2E journeys A, C, D, H |
| 334 | Main Dashboard | `/dashboard` | **VERIFIED WORKING** | E2E all-screens |
| 335 | Company Workspace | `/companies/[id]` | **VERIFIED WORKING** | E2E all-screens |
| 336 | Project Workspace | `/projects/[id]` | **VERIFIED WORKING** | E2E all-screens |
| 337 | Task Management | `/tasks, /tasks/[id]` | **VERIFIED WORKING** | E2E all-screens; journey C |
| 338 | Master Intelligence | `/intelligence` | **VERIFIED WORKING** | E2E all-screens |
| 339 | Specialist Directory | `/specialists, /specialists/[id]` | **VERIFIED WORKING** | E2E journey F |
| 340 | Agent Activity | `/activity` | **VERIFIED WORKING** | E2E all-screens |
| 341 | Knowledge Library | `/knowledge` | **VERIFIED WORKING** | E2E journey B |
| 342 | Memory Centre | `/memory` | **VERIFIED WORKING** | E2E journey E |
| 343 | Approval Centre | `/approvals` | **VERIFIED WORKING** | E2E journey D (inline card), all-screens |
| 344 | Tool Registry | `/tools` | **VERIFIED WORKING** | E2E all-screens |
| 345 | Integrations | `/integrations` | **VERIFIED WORKING** | E2E all-screens (live OAuth blocked by external dependency) |
| 346 | Workflow Builder | `/workflows` | **VERIFIED WORKING** | E2E all-screens |
| 347 | Evaluation Dashboard | `/evals` | **VERIFIED WORKING** | E2E all-screens |
| 348 | Audit Log | `/audit` | **VERIFIED WORKING** | E2E all-screens |
| 349 | Cost Dashboard | `/costs` | **VERIFIED WORKING** | E2E journey H |
| 350 | Settings | `/settings` | **VERIFIED WORKING** | E2E all-screens |
| 351 | User & Permission Management | `/users` | **VERIFIED WORKING** | E2E all-screens |
