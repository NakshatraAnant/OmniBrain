"""CLI: python -m omnibrain.evals.run --suite <id>|all [--limit N] [-v]   (17.22: `uv run python -m evals.run --suite <name>`)"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys


async def _main(args: argparse.Namespace) -> int:
    from omnibrain.core.db import dispose_engines

    from .runner import run_suite
    from .suites import SUITES

    ids = list(SUITES) if args.suite == "all" else args.suite.split(",")
    summary = []
    for sid in ids:
        if sid not in SUITES:
            print(f"unknown suite {sid}; available: {', '.join(SUITES)}")
            return 2
        print(f"== {sid}: {SUITES[sid].title}")
        r = await run_suite(sid, limit=args.limit, verbose=args.verbose)
        summary.append(r)
        m = {k: v for k, v in r["metrics"].items() if k not in ("caveat",)}
        print(f"   total={r['total']} passed={r['passed']} failed={r['failed']} blocked={r['blocked']} suite_passed={r['suite_passed']} "
              f"mode={r['model_mode']} metrics={json.dumps(m, default=str)}" + (f" ERROR={r['error']}" if r["error"] else ""))
    await dispose_engines()
    if args.json:
        print(json.dumps(summary, default=str, indent=1))
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", required=True)
    ap.add_argument("--limit", type=int)
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--json", action="store_true")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    sys.exit(asyncio.run(_main(ap.parse_args())))


if __name__ == "__main__":
    main()
