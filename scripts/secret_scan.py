"""Repository secret scan (stand-in for gitleaks locally; CI runs gitleaks). Scans tracked-candidate files, skipping
git-ignored paths (.env, data/, .venv, node_modules). Exit 1 if a likely secret is found."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git") or "git"  # resolved to an absolute path when available
RULES = {
    "anthropic_key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "openai_key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "fernet_key_assignment": re.compile(r"VAULT_MASTER_KEY\s*=\s*[A-Za-z0-9_\-]{43}="),
    "generic_secret_assignment": re.compile(r"(?i)(?:secret|token|password)\s*[:=]\s*['\"][A-Za-z0-9/_+\-]{24,}['\"]"),
}


def files() -> list[Path]:
    out = subprocess.run([GIT, "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout  # noqa: S603 - fixed argv
    return [ROOT / p for p in out.splitlines() if not p.endswith((".docx", ".png", ".lock", ".svg"))]


def main() -> int:
    hits = []
    for f in files():
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for name, rx in RULES.items():
            for m in rx.finditer(text):
                if "tests/" in f.as_posix() and name in ("private_key", "generic_secret_assignment"):
                    continue
                hits.append(f"{f.relative_to(ROOT)}:{text[:m.start()].count(chr(10)) + 1}: {name}")
    print("\n".join(hits) if hits else f"secret scan: 0 findings in {len(files())} files")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
