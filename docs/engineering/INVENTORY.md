# Inventory

## Starting point (2026-11-26)
The working directory was **empty** (no repository, no code, no git). Machine: Windows 11 Home, Node 24 + pnpm, Docker Desktop
installed but **unusable (no WSL)**, no Python, no PostgreSQL. With the owner's approval a project-local toolchain was installed
(`.toolchain/`: Python 3.12, PostgreSQL 16, pgvector, uv). Another unrelated app ("Atlas") listens on port 3000; OMNIBRAIN uses 3100.

Therefore everything below was created in this build. Classification (current):

| Status | Items |
|---|---|
| Existing and verified (by tests/evals in this build) | DB schema + RLS + migrations (up/down verified); auth (passkeys, sessions, CSRF, step-up); audit chain; policy engine; approvals incl. expiry; durable workflows (chaos-tested); governed executor; sandbox; calculators; retrieval + citations; memory incl. deletion propagation; kill switch; budgets; bridge (mTLS, signing, revocation); API contracts; 19 screens (type-check, build, E2E); backup/restore |
| Existing but unverified | live model adapters (no keys); live OAuth connectors (no apps); OIDC login; Web Push delivery to a real device; S3 object store; Docker Compose, Dockerfiles, CI workflow, Terraform (no Docker/Terraform/AWS) |
| Incomplete | judgement-based specialist evaluations (need live model + LLM judge + reviewer answer keys); owner-written retrieval gold set; LLM entailment check for citations (lexical proxy used) |
| Broken | none known at time of writing (see FINAL_REPORT.md for latest) |
| Missing | production deployment (out of scope without approval); money-moving connectors (forbidden in v1) |
| Requires external credentials | Anthropic/OpenAI keys; Brave/Tavily key; Google/Zoho/Meta/Google Ads/HubSpot OAuth apps; OIDC provider; AWS account; VAPID keys are generated locally |
