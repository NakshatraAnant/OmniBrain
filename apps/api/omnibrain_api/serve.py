"""Run the API with an event loop compatible with psycopg async on every platform (selector loop on Windows)."""

from __future__ import annotations

import asyncio
import os
import sys

import uvicorn


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    config = uvicorn.Config("omnibrain_api.main:app", host=os.environ.get("API_HOST", "127.0.0.1"), port=int(os.environ.get("API_PORT", "8000")),
                            loop="none", proxy_headers=True, log_level=os.environ.get("UVICORN_LOG_LEVEL", "warning"))
    asyncio.run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()
