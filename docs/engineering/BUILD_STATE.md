# BUILD_STATE (resume point)

Last updated: 2026-11-27 (session 2, final verification). Read this, then `NEXT_ACTIONS.md`, before doing anything.

## Environment facts
- Windows 11 Home, **no WSL → Docker cannot run**. Owner approved a project-local toolchain: `.toolchain/env`
  (Python 3.12, PostgreSQL 16, pgvector, uv) + `.venv`. Postgres cluster in `data/pg` (localhost:5432).
- Web app on **port 3100**: port 3000 belongs to another, unrelated app on this machine (do not stop it).
- Start everything: `.venv\Scripts\python.exe scripts\dev.py` · stop: `scripts\stop_stack.ps1` (matches only this repo; it also
  matches anything launched from `apps\web`, e.g. a running `npx playwright install`, so don't run the two together).
- Model mode: **mock** (no provider API keys). Embeddings: local fastembed bge-small-en-v1.5 (384-d).
- `.env` pins the dev worker to the owner tenant (`OMNIBRAIN_WORKER_TENANT`); eval harness and load test run their own
  eval-tenant workers.

## Phases 0–7: state
All eight phases were executed. Final verification run (2026-11-27):
- pytest: 77 tests (unit + integration + acceptance AT-1..AT-12 + security): all passed, none skipped, on 4 consecutive runs (`reports/pytest_final.txt`).
- Evals: `reports/evals_final.txt` (mock mode). Core gates pass: smoke, retrieval, SEC-001, MEM-001, ORC-001, REL-001.
  Judgement-graded specialist suites are BLOCKED (need live model + judge + answer keys), never counted as passes.
- Web: typecheck, lint (real Next rules now active), Vitest 7/7, `next build`, Playwright 8/8 (`reports/e2e_playwright.txt`).
- Scans: secret scan 0, bandit 0 high / 0 medium, pip-audit 0, pnpm audit 0 (`reports/security_scans.txt`).
- Load test (`reports/load_test.json`), restore drill (`reports/restore_drill.json`), fresh-DB bootstrap (`reports/clean_restart.txt`).

## Changes made in the final verification session
- Next 15.1.6 → 15.5.29, React 19.0.9, Vitest 5.1, Playwright 1.64; postcss / @eslint/plugin-kit pinned via `pnpm-workspace.yaml`
  overrides (cleared 48 advisories incl. 5 critical).
- ESLint config was silently empty (legacy config imported as flat config): now FlatCompat `next/core-web-vitals` + `next/typescript`.
- **Bug fixed:** a `# nosec` comment placed inside the hybrid-search SQL string broke `/v1/search` (found by the load test).
- **Bug fixed:** SSE task events were gzip-buffered by the Next proxy, so live task views froze while a task waited for approval
  (found by E2E journey D). The API now sends `Cache-Control: no-cache, no-transform`.
- **Bug fixed:** RES-001: a planted D-grade source was quoted. Low-grade (D/E) sources are now excluded when A–C evidence exists,
  and are flagged "unverified" otherwise.
- Synthesis: table column headers are now row context (not answers); run-in labels are joined to their sentence (smoke back to 50/50).
- **Bug fixed:** per-user rate limits were keyed by client IP (route dependencies ran before auth); now per user.
- Chaos probe fails on a denied/failed side effect; each chaos run uses a fresh eval-tenant company (daily C2 limit).
- New: `scripts/load_test.py`, `scripts/gen_traceability.py`, `docs/engineering/traceability.yaml`, web unit tests,
  `tests/unit/test_synthesis.py`, `tests/unit/test_specialists.py`, `tests/integration/test_vault.py`.

## Not done
See `NEXT_ACTIONS.md` (all remaining items need an external dependency or an owner decision).
