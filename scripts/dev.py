"""Single-command local stack (no Docker required): Postgres (project-local cluster if present), sandbox, API, worker,
bridge gateway and the web app. Ctrl+C stops everything.

    python scripts/dev.py            # all services
    python scripts/dev.py --no-web   # backend only

With Docker available, `docker compose up --build` is the equivalent containerised stack."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = ROOT / ".toolchain" / "env" / "Library" / "bin"


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip())
    env["PYTHONUNBUFFERED"] = "1"
    return env


def wait(url: str, name: str, timeout: float = 90) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:  # noqa: S310  # nosec B310 (fixed localhost health URL)
                if r.status < 500:
                    print(f"  OK {name} ready ({url})")
                    return
        except Exception:  # noqa: BLE001
            time.sleep(1)
    print(f"  FAIL {name} not ready after {timeout}s ({url})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-web", action="store_true")
    a = ap.parse_args()
    env = load_env()
    logs = ROOT / "data" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    procs: list[tuple[str, subprocess.Popen]] = []

    pgdata = ROOT / "data" / "pg"
    if pgdata.exists() and (TOOLCHAIN / ("pg_ctl.exe" if os.name == "nt" else "pg_ctl")).exists():
        # fixed argv: absolute paths into the project-local toolchain, no user input
        subprocess.run([str(TOOLCHAIN / "pg_ctl"), "-D", str(pgdata), "-l", str(ROOT / "data" / "pg.log"), "status"], capture_output=True)  # noqa: S603
        st = subprocess.run([str(TOOLCHAIN / "pg_isready"), "-h", "localhost", "-p", "5432"], capture_output=True)  # noqa: S603
        if st.returncode != 0:
            subprocess.Popen([str(TOOLCHAIN / "pg_ctl"), "-D", str(pgdata), "-l", str(ROOT / "data" / "pg.log"), "start"])  # noqa: S603
            time.sleep(4)
        print("  OK postgres (project-local cluster)")
    subprocess.run([py, "-m", "omnibrain.core.migrate", "up"], cwd=ROOT, env=env, check=True)  # noqa: S603 - fixed argv

    def start(name: str, args: list[str], cwd: Path = ROOT, extra: dict[str, str] | None = None) -> None:
        f = (logs / f"{name}.log").open("ab")
        p = subprocess.Popen(args, cwd=cwd, env={**env, **(extra or {})}, stdout=f, stderr=subprocess.STDOUT)  # noqa: S603
        procs.append((name, p))
        print(f"  -> {name} (pid {p.pid}, log data/logs/{name}.log)")

    start("sandbox", [py, "-m", "uvicorn", "sandbox_service.main:app", "--port", "8100", "--log-level", "warning"])
    start("api", [py, "-m", "omnibrain_api.serve"])
    start("worker", [py, "-m", "omnibrain_worker.main"])
    start("bridge-gateway", [py, "-m", "omnibrain_bridge.gateway"], extra={"BRIDGE_PORT": "8443"})
    wait("http://127.0.0.1:8100/health", "sandbox")
    wait("http://127.0.0.1:8000/ready", "api")
    if not a.no_web:
        npm = shutil.which("pnpm") or shutil.which("npm")
        web = ROOT / "apps" / "web"
        if npm and (web / "node_modules").exists():
            start("web", [npm, "run", "dev"], cwd=web)
            wait("http://127.0.0.1:3100/login", "web", 180)
        else:
            print("  ! web skipped: run `pnpm install` in apps/web first")
    print("\nOMNIBRAIN is running:  web http://localhost:3100   api http://localhost:8000/docs   sandbox :8100   bridge wss://localhost:8443")
    try:
        while all(p.poll() is None for _, p in procs):
            time.sleep(1)
        for n, p in procs:
            if p.poll() is not None:
                print(f"service {n} exited with {p.returncode}; see data/logs/{n}.log")
    except KeyboardInterrupt:
        pass
    finally:
        for _, p in procs:
            if p.poll() is None:
                p.terminate()
        print("stopped")


if __name__ == "__main__":
    main()
