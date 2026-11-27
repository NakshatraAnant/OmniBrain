# Implementation status

Last verified: **2026-11-27** on the owner's Windows 11 laptop (project-local toolchain, no Docker). Labels are the six from the
build brief; a capability is **VERIFIED WORKING** only if a named test or evaluation was executed and passed in this build.
Full requirement-level mapping: [`docs/engineering/IMPLEMENTATION_TRACEABILITY.md`](docs/engineering/IMPLEMENTATION_TRACEABILITY.md).
Engineering report: [`docs/engineering/FINAL_REPORT.md`](docs/engineering/FINAL_REPORT.md).

> **Model mode: MOCK.** No model API key is configured, so planning is deterministic and answers are extractive (quoted
> evidence only). Everything marked VERIFIED below was verified in mock mode. Live-model behaviour is unverified until a key is added.

| Module | Status | Evidence | Gap / dependency |
|---|---|---|---|
| Database schema, RLS, migrations 0001–0006 | VERIFIED WORKING | `migrate verify` (up → down → up); fresh-DB bootstrap (`reports/clean_restart.txt`); AT-2 | — |
| Auth: passkeys, sessions, CSRF, step-up, RBAC + company grants | VERIFIED WORKING | AT-1, `test_csrf_required_for_cookie_sessions`, `test_rbac_viewer_and_grants` | AT-1 used a software authenticator; OIDC is BLOCKED BY EXTERNAL DEPENDENCY |
| Audit log (hash chain, partitions, immutability, export) | VERIFIED WORKING | AT-11; chain verified on fresh DB and restored backup | — |
| Policy engine (C0–C8, permission matrix, rules, kill switch, limits) | VERIFIED WORKING | `tests/unit/test_policy.py` (17), AT-4, AT-10, SEC-001 | C5–C8 denied by feature flag in v1 (by design) |
| Approvals (what/why/impact/reversibility, expiry, exactly-once) | VERIFIED WORKING | AT-5, E2E journey D | — |
| Durable workflow engine (leases, ledger, signals, compensation) | VERIFIED WORKING | AT-6, REL-001 (4 worker kills, 0 duplicates) | Temporal not used (ADR-004) |
| Orchestrator (interpret, plan, route, synthesise, verify, critic) | VERIFIED WORKING | smoke 50/50, ORC-001 97.7 %, E2E A–C | Mock mode only; live LLM planning BLOCKED BY EXTERNAL DEPENDENCY |
| 14 specialist configurations (27 fields each) | VERIFIED WORKING | `tests/unit/test_specialists.py`, Specialist Directory | — |
| Specialist competency evidence (levels) | PARTIALLY IMPLEMENTED | E2E journey F; deterministic suites pass | Judgement suites blocked: need live model, LLM judge, reviewer answer keys |
| Retrieval (hybrid vector + keyword, RRF, rerank, citations) | VERIFIED WORKING | retrieval gold set 200/200, R@10 1.00, citation accuracy 1.00; AT-8 | Gold set is template-generated; owner-written set (Table 197) outstanding; lexical reranker |
| Knowledge ingestion (parsers, chunking, versions, dedupe, freshness) | VERIFIED WORKING | E2E journey B, `test_upload_validation` | — |
| Memory (scoped, versioned, edit/delete, propagation, decisions) | VERIFIED WORKING | MEM-001 100/100 (0 leaks), AT-9, E2E journey E | Rule-based extraction in mock mode |
| Tool registry and governed executor | VERIFIED WORKING | AT-3, AT-4, SEC-001 | — |
| Connectors (Google Workspace, Zoho Books, Google Ads, Meta, HubSpot, email) | BLOCKED BY EXTERNAL DEPENDENCY | Mock mode exercised by specialist suites | OAuth apps / developer tokens; email sending is mock-outbox by design (17.25) |
| Computation sandbox | VERIFIED WORKING | `tests/unit/test_sandbox.py`, AT-3 | Process sandbox; container isolation (Dockerfile) unverified |
| Evaluation infrastructure (30 suites, results, levels, dashboard) | VERIFIED WORKING | `reports/evals_final.txt` | Regression-compare view has no automated test |
| Observability, tracing, redaction | VERIFIED WORKING | trace view in E2E; redaction unit test | No external OTLP collector configured |
| Cost tracking and hard budget caps | VERIFIED WORKING | AT-7, E2E journey H | — |
| Secrets vault (references only, encrypted) | VERIFIED WORKING | `tests/integration/test_vault.py`, secret scan 0 findings | Cloud secrets manager backend not implemented |
| Bridge (mTLS, enrolment, approval, capabilities, signing, revocation) | VERIFIED WORKING | `tests/security/test_bridge.py` | — |
| Backup and restore | VERIFIED WORKING | AT-12; drill 13.9 s vs RTO 4 h | Off-site copies need cloud storage |
| Web PWA: 19 screens + login/setup | VERIFIED WORKING | E2E 9/9 (journeys A–F, H, Ctrl+K switcher + all 19 screens), typecheck, lint, build, Vitest 7/7; redesigned UI checked in browser at desktop + mobile, light + dark | WCAG 2.2 AA not audited (no axe run) |
| Web Push notifications | IMPLEMENTED BUT UNVERIFIED | VAPID keys + subscribe endpoint | Delivery to a real push service not exercised |
| Object storage | PARTIALLY IMPLEMENTED | local filesystem backend in use | S3 backend needs an AWS account |
| Model adapters (Anthropic, OpenAI) | BLOCKED BY EXTERNAL DEPENDENCY | mock adapter exercised everywhere | API keys |
| Web search providers | BLOCKED BY EXTERNAL DEPENDENCY | — | Brave or Tavily key |
| Docker Compose + Dockerfiles | IMPLEMENTED BUT UNVERIFIED | files present | Docker unusable on this machine (no WSL) |
| CI workflow | IMPLEMENTED BUT UNVERIFIED | `.github/workflows/ci.yml` | Never run on a GitHub runner |
| Terraform IaC | IMPLEMENTED BUT UNVERIFIED | `infra/terraform/main.tf` | AWS account + approval for billable infrastructure |
| Production deployment | NOT IMPLEMENTED | — | Requires owner approval |

Nothing is currently **FAILED**. Defects found during final verification were fixed and re-verified. They include: search broken by a
misplaced lint annotation, SSE events buffered by the web proxy's gzip, a planted D-grade source being quoted (RES-001), and per-user
rate limits that were actually per IP. Details are in the final report, section F.
