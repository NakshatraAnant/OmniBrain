"""Credentials are stored only as encrypted vault references (17.8): ciphertext at rest, round-trip, revocation."""

from __future__ import annotations

import pytest
from omnibrain.core.db import tenant_tx
from omnibrain.core.errors import NotFound
from omnibrain.core.vault import get_vault
from sqlalchemy import text


async def test_vault_encrypts_round_trips_and_revokes(ectx) -> None:  # noqa: ANN001
    v = get_vault()
    secret = {"access_token": "plain-test-token-7f3a", "scope": "read"}
    async with tenant_tx(ectx["tenant_id"]) as conn:
        ref = await v.put(conn, ectx["tenant_id"], secret)
        assert ref.startswith("vault://local/")
        raw = (await conn.execute(text("SELECT ciphertext FROM vault_secrets WHERE ref = :r"), {"r": ref})).scalar_one()
        assert b"plain-test-token-7f3a" not in bytes(raw)
        assert await v.get(conn, ref) == secret
        await v.revoke(conn, ref)
        with pytest.raises(NotFound):
            await v.get(conn, ref)
