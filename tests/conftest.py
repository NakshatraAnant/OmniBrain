"""Shared fixtures. Integration/acceptance tests run against the locally running stack (scripts/dev.py) and the
project database; unit tests need nothing. The evaluation tenant is used for all writes (owner data is not modified)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())
os.environ.setdefault("OMNIBRAIN_ENV", "development")
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

API = os.environ.get("OMNIBRAIN_TEST_API", "http://127.0.0.1:8000")
OWNER = os.environ.get("OMNIBRAIN_OWNER_EMAIL", "owner@omnibrain.local")
EVAL = "eval-harness@omnibrain.local"


def api_up() -> bool:
    try:
        return httpx.get(f"{API}/ready", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


needs_stack = pytest.mark.skipif(not api_up(), reason="local stack not running (python scripts/dev.py)")


class Client:
    def __init__(self, email: str) -> None:
        self.c = httpx.Client(base_url=API, timeout=60)
        r = self.c.post("/v1/auth/dev-login", json={"email": email})
        r.raise_for_status()
        self.csrf = r.json()["csrf_token"]

    def get(self, path: str, **kw):  # noqa: ANN201
        return self.c.get(path, **kw)

    def post(self, path: str, json=None, headers=None, **kw):  # noqa: ANN001, ANN201
        return self.c.post(path, json=json, headers={"X-CSRF-Token": self.csrf, **(headers or {})}, **kw)

    def patch(self, path: str, json=None, headers=None):  # noqa: ANN001, ANN201
        return self.c.patch(path, json=json, headers={"X-CSRF-Token": self.csrf, **(headers or {})})

    def delete(self, path: str, headers=None):  # noqa: ANN001, ANN201
        return self.c.delete(path, headers={"X-CSRF-Token": self.csrf, **(headers or {})})


@pytest.fixture(scope="session")
def owner_client() -> Client:
    return Client(OWNER)


@pytest.fixture(scope="session")
def eval_client() -> Client:
    return Client(EVAL)


@pytest.fixture(scope="session")
async def ectx():  # noqa: ANN201
    from omnibrain.evals.harness import eval_context

    return await eval_context()
