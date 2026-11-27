# OMNIBRAIN v2.0

A governed business-intelligence runtime built from `knowledge/seed/OMNIBRAIN_v2.0_ULTIMATE_MASTER_BLUEPRINT.docx`
(the authoritative specification). One orchestrating intelligence loads fourteen versioned specialist configurations; every
tool call passes the C0–C8 policy engine; every number in a deliverable is computed in an isolated sandbox; every claim from
retrieval carries a verified citation; memory is scoped per company/project; long tasks run as durable workflows.

**Current status:** see [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) and the final report in
[`docs/engineering/FINAL_REPORT.md`](docs/engineering/FINAL_REPORT.md). Without model API keys the system runs in a clearly
labelled **MOCK** mode (deterministic planner + extractive synthesis); configure keys for live reasoning.

## Quick start (Windows, no Docker — the tested path)

```powershell
.venv\Scripts\python.exe scripts\dev.py
```

Then open http://localhost:3100 (API docs: http://localhost:8000/docs). First-time setup: [`LOCAL_SETUP.md`](LOCAL_SETUP.md).

## Quick start (Docker)

```powershell
docker compose up --build
```

(Requires Docker with WSL2 on Windows. The Compose stack is provided but was not runnable on the build machine.)

## Layout

```
apps/      web (Next.js PWA) · api (FastAPI) · worker · sandbox · bridge (daemon + mTLS gateway)
packages/  core · orchestrator · specialists · retrieval · memory · tools · policy · models · workflows · evals · observability
evals/     versioned evaluation datasets            knowledge/seed/  the blueprint (ingested on seed)
infra/     db migrations · Dockerfiles · Terraform   docs/            ADRs and engineering docs
tests/     unit · integration · security · acceptance (AT-1..AT-12) — web E2E in apps/web/tests/e2e
scripts/   dev launcher · seed · backup/restore drill · generators · scans
```

## Docs
[DEVELOPMENT](DEVELOPMENT.md) · [LOCAL_SETUP](LOCAL_SETUP.md) · [TESTING](TESTING.md) · [SECURITY](SECURITY.md) ·
[Architecture](docs/engineering/ARCHITECTURE_OVERVIEW.md) · [Traceability](docs/engineering/IMPLEMENTATION_TRACEABILITY.md) · [ADRs](docs/adr)
