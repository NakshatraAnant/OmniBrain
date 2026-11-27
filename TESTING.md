# Testing

Start the stack first for everything except unit tests: `.venv\Scripts\python.exe scripts\dev.py`.

| Layer | Command | What it covers |
|---|---|---|
| Unit | `pytest tests/unit` | policy vectors, state machine, redaction, audit hash, webhook HMAC, calculators vs blueprint worked examples, sandbox escape attempts, chunking, citations, injection filtering, calibration |
| Integration / contract | `pytest tests/integration` | OpenAPI surface, error shape, CSRF, Idempotency-Key replay/mismatch, SSE + Last-Event-ID, If-Match, policy simulate, upload validation, RBAC + company grants, webhook signatures, auth rate limits |
| Security | `pytest tests/security` | bridge pen-test checklist (enrolment, mTLS, allow-lists, signatures, revocation) |
| Acceptance | `pytest tests/acceptance -m acceptance` | AT-1 … AT-12 (17.22) |
| Evaluation | `python -m omnibrain.evals.run --suite all` | smoke, retrieval gold set, SEC-001, MEM-001, ORC-001, CRT-001, REL-001, specialist suites |
| Web unit | `cd apps/web; pnpm test` | Vitest: display formatting, XSS-safe deliverable renderer, API client (CSRF double-submit, idempotency key, error envelope) |
| Web | `cd apps/web; pnpm typecheck; pnpm lint; pnpm build; pnpm e2e` | strict types, Next core-web-vitals + TypeScript lint rules, production build, Playwright journeys A–F, H + all 19 screens (G is AT-6/REL-001) |
| Restore drill | `python scripts/backup.py drill` | AT-12 evidence in `reports/restore_drill.json` |
| Load | `python scripts/load_test.py` | p50/p95/p99, throughput and error rate for a read mix (c=1…50), hybrid search, and the task pipeline → `reports/load_test.json` (eval tenant; starts its own eval-tenant worker) |
| Clean bootstrap | `python -m omnibrain.core.migrate verify` | migrations up → down → up on a scratch DB; the full fresh-database procedure and its last result are in `reports/clean_restart.txt` |
| Traceability | `python scripts/gen_traceability.py` | validates `docs/engineering/traceability.yaml` (labels, files exist, evidence for every VERIFIED row) and regenerates the matrix |
| Scans | `python scripts/secret_scan.py`, `bandit -r packages apps -ll`, `pip-audit -r requirements.lock`, `pnpm audit` | |

Notes
- Integration/acceptance tests write only to the isolated evaluation tenant (and a dedicated AT-1 user / "E2E Test Co").
- Eval evidence is stored in `eval_runs` / `eval_results` and shown in the Evaluation Dashboard; blocked cases never count as passes.
- Final evidence from this build: `reports/pytest_final.txt`, `reports/evals_final.txt`, `reports/e2e_playwright.txt`, `reports/web_unit.txt`,
  `reports/load_test.json`, `reports/restore_drill.json`, `reports/security_scans.txt`, `reports/clean_restart.txt`.
- In mock mode, judgement cases are BLOCKED; configure a live model and reviewer answer keys to run them.
