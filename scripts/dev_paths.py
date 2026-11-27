"""Write a .pth file into the active venv so all monorepo packages/apps are importable (dev only)."""
import site
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
dirs = sorted(str(p) for p in (root / "packages").iterdir() if p.is_dir()) + [
    str(root / "apps" / a) for a in ("api", "worker", "bridge", "sandbox")]
target = Path(site.getsitepackages()[-1]) / "omnibrain-dev.pth"
target.write_text("\n".join(dirs) + "\n", encoding="utf-8")
print(f"wrote {target} ({len(dirs)} paths) for {sys.executable}")
