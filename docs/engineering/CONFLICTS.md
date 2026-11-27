# Conflicts, deviations and assumptions

| # | Blueprint says | What was done | Why | Option to restore |
|---|---|---|---|---|
| 1 | Local dev via docker-compose (17.24) | Compose provided; tested path is a project-local toolchain + `scripts/dev.py` | No WSL → Docker cannot run; owner approved local toolchain | Install WSL2, `docker compose up --build` |
| 2 | Passkeys via managed OIDC (ADR-007) | Self-hosted WebAuthn; OIDC endpoint stub | No IdP account | Configure `OMNIBRAIN_OIDC_*` and finish the callback |
| 3 | Hosted sandbox / gVisor (ADR-009) | Process sandbox locally; container hardening in Compose | No Docker | Run sandbox container with gVisor runtime |
| 4 | `memory_items.embedding vector(1024)` (14.4.2) | `vector(384)` | Local model dimension (ADR-013) | Migration + re-embed if a 1024-d model is chosen |
| 5 | `steps.kind` (plan/llm/tool/compute/verify/approval) | added `retrieve`, `synthesize` | finer trace | — |
| 6 | Tables in 17.11 lack tenant_id on some rows | tenant_id on every row + RLS everywhere | 17.8 data isolation | — |
| 7 | POST /bridge/tasks/{id}/result (17.16) | results return over the authenticated mTLS WebSocket | gateway authenticates by client cert on the WS channel | add an mTLS HTTPS endpoint if needed |
| 8 | Retrieval gold set: 200–500 real questions | 200 template-generated questions from labelled tables | no owner questions available | owner writes real questions (`evals/cases/retrieval_gold.yaml`) |
| 9 | ORC-001: 300 labelled requests | 300 templated requests written by implementer | no labelled real requests | replace with real labelled requests |
| 10 | Critic uses a different model family | deterministic critic (recomputation + source checks) in mock mode; LLM critic route configured | no model keys | add keys |
| 11 | Python packaging with uv | uv used for locking; runtime via venv + `.pth` paths | monorepo with namespace packages | — |
| 12 | Web on :3000 implied | :3100 | port 3000 used by another local app | change `apps/web/package.json` + `OMNIBRAIN_WEB_ORIGIN` |
| 13 | Rate limits | in-process sliding windows | single instance v1 | Redis/DB-backed limiter for multi-instance |
| 14 | STR-001 P(≤18 m) ≈ 87% | not scored | generating distributions not specified in the blueprint | owner supplies distributions |
