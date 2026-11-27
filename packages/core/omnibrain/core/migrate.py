"""Numbered SQL migration runner (expand → migrate → contract). Each NNNN_name has .up.sql and .down.sql.

Usage: python -m omnibrain.core.migrate {up|down [N]|status|verify}
`verify` runs up → down(all) → up on a scratch database to prove reversibility (17.11 migration strategy).
"""

from __future__ import annotations

import hashlib
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg

from .config import get_settings


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    up: Path
    down: Path

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.up.read_bytes()).hexdigest()


def _plain_url(url: str) -> str:
    return re.sub(r"^postgresql\+\w+://", "postgresql://", url)


def discover(directory: Path | None = None) -> list[Migration]:
    d = directory or get_settings().migrations_dir
    out = []
    for up in sorted(d.glob("*.up.sql")):
        m = re.match(r"(\d{4})_(.+)\.up\.sql$", up.name)
        if not m:
            continue
        down = up.with_name(up.name.replace(".up.sql", ".down.sql"))
        if not down.exists():
            raise RuntimeError(f"missing down migration for {up.name}")
        out.append(Migration(int(m.group(1)), m.group(2), up, down))
    versions = [m.version for m in out]
    if versions != sorted(set(versions)):
        raise RuntimeError("duplicate migration versions")
    return out


def _ensure_table(conn: psycopg.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version int PRIMARY KEY, name text NOT NULL, "
        "checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now(), duration_ms int)"
    )


def applied(conn: psycopg.Connection) -> dict[int, str]:
    _ensure_table(conn)
    return {r[0]: r[1] for r in conn.execute("SELECT version, checksum FROM schema_migrations")}


def up(url: str | None = None, target: int | None = None) -> list[int]:
    url = _plain_url(url or get_settings().database_admin_url)
    done: list[int] = []
    with psycopg.connect(url, autocommit=False) as conn:
        state = applied(conn)
        conn.commit()
        for m in discover():
            if target is not None and m.version > target:
                break
            if m.version in state:
                if state[m.version] != m.checksum:
                    raise RuntimeError(f"checksum mismatch for applied migration {m.version}_{m.name} (edit = new migration)")
                continue
            t0 = time.monotonic()
            with conn.transaction():
                conn.execute(m.up.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, checksum, duration_ms) VALUES (%s, %s, %s, %s)",
                    (m.version, m.name, m.checksum, int((time.monotonic() - t0) * 1000)),
                )
            done.append(m.version)
            print(f"applied {m.version:04d}_{m.name}")
    return done


def down(url: str | None = None, steps: int = 1, allow_destructive: bool = False) -> list[int]:
    url = _plain_url(url or get_settings().database_admin_url)
    reverted: list[int] = []
    migs = {m.version: m for m in discover()}
    with psycopg.connect(url, autocommit=False) as conn:
        state = sorted(applied(conn), reverse=True)
        conn.commit()
        for v in state[:steps]:
            m = migs[v]
            with conn.transaction():
                if allow_destructive:
                    conn.execute("SET LOCAL omnibrain.allow_destructive_down = 'on'")
                conn.execute(m.down.read_text(encoding="utf-8"))
                conn.execute("DELETE FROM schema_migrations WHERE version = %s", (v,))
            reverted.append(v)
            print(f"reverted {v:04d}_{m.name}")
    return reverted


def status(url: str | None = None) -> list[tuple[int, str, bool]]:
    url = _plain_url(url or get_settings().database_admin_url)
    with psycopg.connect(url) as conn:
        state = applied(conn)
    return [(m.version, m.name, m.version in state) for m in discover()]


def verify(scratch_db: str = "omnibrain_migration_check") -> dict[str, object]:
    """Create a scratch DB, apply all, revert all, re-apply all. Raises on any failure."""
    admin = _plain_url(get_settings().database_admin_url)
    base, _, _db = admin.rpartition("/")
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{scratch_db}"')
        c.execute(f'CREATE DATABASE "{scratch_db}"')
    url = f"{base}/{scratch_db}"
    t0 = time.monotonic()
    first = up(url)
    rev = down(url, steps=len(first), allow_destructive=True)
    second = up(url)
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{scratch_db}"')
    return {"applied": first, "reverted": rev, "reapplied": second, "ms": int((time.monotonic() - t0) * 1000)}


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "up"
    if cmd == "up":
        up()
    elif cmd == "down":
        down(steps=int(argv[2]) if len(argv) > 2 else 1)
    elif cmd == "status":
        for v, n, a in status():
            print(f"{v:04d}_{n}: {'applied' if a else 'pending'}")
    elif cmd == "verify":
        print(verify())
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
