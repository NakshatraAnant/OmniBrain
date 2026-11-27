# Local setup

## Path A — project-local toolchain (tested on Windows 11, no Docker/WSL)

Everything lives inside the repository folder; deleting `.toolchain/`, `.venv/` and `data/` removes it.

1. Toolchain (Python 3.12, PostgreSQL 16, pgvector, uv) via micromamba:
   ```powershell
   curl.exe -L -o .toolchain\micromamba.exe https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-win-64
   $env:MAMBA_ROOT_PREFIX = "$PWD\.toolchain\mamba"; .toolchain\micromamba.exe create -y -p "$PWD\.toolchain\env" -c conda-forge python=3.12 postgresql=16 pgvector uv
   ```
2. Python environment:
   ```powershell
   .toolchain\env\Library\bin\uv.exe venv .venv --python .toolchain\env\python.exe
   .toolchain\env\Library\bin\uv.exe pip install -r requirements.lock --python .venv\Scripts\python.exe
   .toolchain\env\Library\bin\uv.exe pip install numpy pandas scipy --python .venv\Scripts\python.exe
   .venv\Scripts\python.exe scripts\dev_paths.py
   ```
3. Database cluster (once): `initdb -D data\pg -U postgres --auth=scram-sha-256 --pwfile=<file>`, start it with
   `pg_ctl -D data\pg -l data\pg.log start`, then create roles/databases with `infra/db/init/00_roles.sh`
   (`POSTGRES_USER=postgres POSTGRES_DB=postgres PGPASSWORD=<pw> bash infra/db/init/00_roles.sh` from Git Bash).
4. Secrets and seed:
   ```powershell
   .venv\Scripts\python.exe scripts\gen_secrets.py
   .venv\Scripts\python.exe -m omnibrain.core.migrate up
   .venv\Scripts\python.exe scripts\seed.py
   ```
   The seed prints a one-time passkey enrolment link (`/setup?token=…`). The first ingestion downloads the 130 MB embedding model.
5. Web dependencies: `cd apps\web; pnpm install`.
6. Run: `.venv\Scripts\python.exe scripts\dev.py` → http://localhost:3100. Stop: `scripts\stop_stack.ps1`.

## Path B — Docker Compose
`docker compose up --build` (db, migrate+seed, api, worker, sandbox on an internal network, bridge-gateway, web, 15-min backup loop;
`--profile observability` adds Jaeger). Not verified on the build machine (no WSL).

## Configuration
All settings are environment variables — see `.env.example`. Notable:
- `OMNIBRAIN_ANTHROPIC_API_KEY` / `OMNIBRAIN_OPENAI_API_KEY` → live model routing (otherwise labelled MOCK).
- `OMNIBRAIN_WEB_SEARCH_PROVIDER=brave|tavily` + key → live web research (otherwise mock fixtures).
- Connector OAuth apps (`GOOGLE_*`, `ZOHO_*`, `META_*`, `GOOGLE_ADS_*`, `HUBSPOT_*`) → live integrations; without them only explicitly
  connected mock adapters exist.
- `OMNIBRAIN_DEV_LOGIN=true` enables the development login (ignored outside development/test; shown as a banner).
- The web app runs on **3100** (port 3000 may be used by other local apps).
