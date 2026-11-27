# Convenience targets (Git Bash / Linux). On Windows PowerShell use the commands in DEVELOPMENT.md directly.
PY ?= .venv/Scripts/python.exe
.PHONY: dev migrate seed test acceptance evals e2e web-check scans drill
dev: ; $(PY) scripts/dev.py
migrate: ; $(PY) -m omnibrain.core.migrate up
seed: ; $(PY) scripts/seed.py
test: ; $(PY) -m pytest tests/unit tests/integration tests/security -q
acceptance: ; $(PY) -m pytest tests/acceptance -q
evals: ; $(PY) -m omnibrain.evals.run --suite all
e2e: ; cd apps/web && pnpm e2e
web-check: ; cd apps/web && pnpm typecheck && pnpm build
scans: ; $(PY) scripts/secret_scan.py && .venv/Scripts/bandit -q -r packages apps -ll && .venv/Scripts/pip-audit -r requirements.lock
drill: ; $(PY) scripts/backup.py drill
