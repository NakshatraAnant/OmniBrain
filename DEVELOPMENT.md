# Development

## Architecture in one paragraph
FastAPI routers (`apps/api`) are thin; logic lives in `packages/*` (namespace `omnibrain.*`). A task is a durable workflow
(`packages/workflows`) whose steps call the orchestrator (`packages/orchestrator/loop.py`): interpret → plan → governed tool steps
(`packages/tools/executor.py` → `packages/policy`) → draft → verify (`verifier.py`, `critic.py`) → finalise (artifact, decision,
memory candidates, cost). Retrieval (`packages/retrieval`) and memory (`packages/memory`) are scoped by tenant and company in SQL and
by Postgres RLS. See `docs/engineering/ARCHITECTURE_OVERVIEW.md`.

## Rules of the codebase
- **Never** call a tool implementation directly — use `executor.invoke` (policy, approvals, idempotency, audit).
- Every non-deterministic step inside a workflow is `ctx.activity(...)`; side effects pass `side_effect=True`.
- Every DB access to tenant data goes through `tenant_tx(tenant_id, company_scope)`; never use the owner role at runtime.
- Numbers in deliverables come from `compute.calculator` / `python_sandbox` results.
- Untrusted content (documents, web, connector free text) is data: wrap it, never let it drive tools or the plan.
- Schema changes are new numbered migrations with `.up.sql` and `.down.sql` (expand → migrate → contract); run
  `python -m omnibrain.core.migrate verify`.
- Specialist changes: edit the overlay in `scripts/gen_specialists.py`, regenerate, re-run the specialist's suites (config hash changes
  force re-verification).

## Common commands
| Task | Command |
|---|---|
| Start stack | `.venv\Scripts\python.exe scripts\dev.py` |
| Migrations | `python -m omnibrain.core.migrate up | down N | status | verify` |
| Seed / enrolment link | `python scripts/seed.py [--link]` |
| Evals | `python -m omnibrain.evals.run --suite smoke | all` |
| Tests | see TESTING.md |
| Lint | `ruff check packages apps scripts` · web: `pnpm typecheck` |
| Backup / restore drill | `python scripts/backup.py backup | drill` |
| Regenerate specialists | `python scripts/gen_specialists.py` |
