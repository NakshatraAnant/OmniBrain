"""Backup and restore drill (Phase 7, AT-12).

  python scripts/backup.py backup              # pg_dump -Fc of the omnibrain database into backups/
  python scripts/backup.py drill               # backup → restore into a scratch DB → verify → report timing vs RTO
  python scripts/backup.py loop --minutes 15   # periodic backups (local stand-in for managed PITR; RPO ≤ interval)

Verification after restore: schema version matches, row counts of key tables match the source, and every tenant's audit
hash chain verifies in the restored copy. Production RPO ≤ 15 min relies on managed Postgres PITR (not available locally).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".toolchain" / "env" / "Library" / "bin"
TABLES = ["tenants", "users", "companies", "projects", "tasks", "approvals", "documents", "chunks", "memory_items", "decisions",
          "tool_calls", "cost_events", "audit_events", "eval_runs"]
RTO_SECONDS = 4 * 3600


def _env() -> dict[str, str]:
    env = dict(os.environ)
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip())
    return env


def _url(env: dict[str, str]) -> str:
    return re.sub(r"^postgresql\+\w+://", "postgresql://", env.get("OMNIBRAIN_DATABASE_ADMIN_URL",
                                                                   "postgresql://omnibrain_owner:omnibrain_owner@localhost:5432/omnibrain"))


def tool(name: str) -> str:
    exe = BIN / (f"{name}.exe" if os.name == "nt" else name)
    return str(exe) if exe.exists() else (shutil.which(name) or name)


def backup() -> Path:
    env = _env()
    out = ROOT / "backups"
    out.mkdir(exist_ok=True)
    f = out / f"omnibrain-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.dump"
    subprocess.run([tool("pg_dump"), "-Fc", "--no-owner", "-f", str(f), _url(env)], check=True)  # noqa: S603
    return f


def counts(url: str) -> dict[str, int]:
    import psycopg

    with psycopg.connect(url) as c:
        return {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}  # noqa: S608  # nosec B608 (fixed table list)


def verify_audit(url: str) -> dict[str, object]:
    async def go() -> dict[str, object]:
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import create_async_engine

        sys.path[:0] = [str(ROOT / "packages" / p) for p in ("core", "observability")]
        from omnibrain.core.audit import verify_chain

        eng = create_async_engine(url.replace("postgresql://", "postgresql+psycopg://"))
        out = {}
        async with eng.connect() as conn:
            tenants = [r[0] for r in (await conn.execute(text("SELECT id FROM tenants"))).all()]
            for t in tenants:
                r = await verify_chain(conn, t)
                out[str(t)] = {"ok": r["ok"], "checked": r["checked"]}
        await eng.dispose()
        return out
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(go())


def drill() -> dict[str, object]:
    env = _env()
    src = _url(env)
    t0 = time.monotonic()
    f = backup()
    t_backup = time.monotonic() - t0
    base, _, _ = src.rpartition("/")
    scratch = "omnibrain_restore_drill"
    import psycopg

    with psycopg.connect(src, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{scratch}"')
        c.execute(f'CREATE DATABASE "{scratch}"')
    t1 = time.monotonic()
    r = subprocess.run([tool("pg_restore"), "--no-owner", "-d", f"{base}/{scratch}", str(f)], capture_output=True, text=True)  # noqa: S603
    t_restore = time.monotonic() - t1
    src_counts = counts(src)
    dst_counts = counts(f"{base}/{scratch}")
    audit = verify_audit(f"{base}/{scratch}")
    with psycopg.connect(f"{base}/{scratch}") as c:
        v_dst = c.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
    with psycopg.connect(src) as c:
        v_src = c.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
    with psycopg.connect(src, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{scratch}"')
    # pg_restore may report benign errors (e.g. extensions pre-created in template1); counts + chain decide success.
    mismatched = {k: (src_counts[k], dst_counts[k]) for k in TABLES if dst_counts[k] < src_counts[k]}
    total = time.monotonic() - t0
    ok = not mismatched and all(a["ok"] for a in audit.values()) and v_src == v_dst
    report = {"ok": ok, "backup_file": str(f.relative_to(ROOT)), "backup_bytes": f.stat().st_size, "backup_s": round(t_backup, 2),
              "restore_s": round(t_restore, 2), "total_s": round(total, 2), "rto_target_s": RTO_SECONDS, "within_rto": total <= RTO_SECONDS,
              "schema_version": {"source": v_src, "restored": v_dst}, "row_counts": dst_counts, "count_mismatches": mismatched,
              "audit_chains": audit, "pg_restore_warnings": len([x for x in r.stderr.splitlines() if "error" in x.lower()]),
              "at": datetime.now(UTC).isoformat()}
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "restore_drill.json").write_text(json.dumps(report, indent=1))
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["backup", "drill", "loop"])
    ap.add_argument("--minutes", type=int, default=15)
    a = ap.parse_args()
    if a.cmd == "backup":
        print(backup())
    elif a.cmd == "drill":
        print(json.dumps(drill(), indent=1))
    else:
        while True:
            print(f"backup written: {backup()}", flush=True)
            time.sleep(a.minutes * 60)


if __name__ == "__main__":
    main()
