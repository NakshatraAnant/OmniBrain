"""Secrets abstraction. Credentials are stored only as vault references; the model never sees them.

LocalVault: AES-128-CBC+HMAC (Fernet) encrypted rows keyed by OMNIBRAIN_VAULT_MASTER_KEY — for local dev.
A cloud secrets-manager backend (AWS Secrets Manager / GCP Secret Manager) implements the same interface.
"""

from __future__ import annotations

import json
import secrets
import uuid
from typing import Any, Protocol

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .config import get_settings
from .errors import ExternalDependencyMissing, NotFound


class SecretsBackend(Protocol):
    async def put(self, conn: AsyncConnection, tenant_id: uuid.UUID, value: dict[str, Any], ref: str | None = None) -> str: ...
    async def get(self, conn: AsyncConnection, ref: str) -> dict[str, Any]: ...
    async def revoke(self, conn: AsyncConnection, ref: str) -> None: ...


class LocalVault:
    def __init__(self, master_key: str | None = None) -> None:
        key = master_key or get_settings().vault_master_key
        if not key:
            raise ExternalDependencyMissing("OMNIBRAIN_VAULT_MASTER_KEY is not set; run scripts/gen_secrets.py")
        self._f = Fernet(key.encode())

    async def put(self, conn: AsyncConnection, tenant_id: uuid.UUID | str, value: dict[str, Any], ref: str | None = None) -> str:
        ref = ref or f"vault://local/{tenant_id}/{secrets.token_hex(12)}"
        ct = self._f.encrypt(json.dumps(value).encode())
        await conn.execute(
            text("INSERT INTO vault_secrets (ref, tenant_id, ciphertext) VALUES (:r, :t, :c) "
                 "ON CONFLICT (ref) DO UPDATE SET ciphertext = EXCLUDED.ciphertext, rotated_at = now(), revoked_at = NULL"),
            {"r": ref, "t": str(tenant_id), "c": ct})
        return ref

    async def get(self, conn: AsyncConnection, ref: str) -> dict[str, Any]:
        row = (await conn.execute(text("SELECT ciphertext, revoked_at FROM vault_secrets WHERE ref = :r"), {"r": ref})).first()
        if not row or row.revoked_at is not None:
            raise NotFound("credential reference not found or revoked")
        try:
            return json.loads(self._f.decrypt(bytes(row.ciphertext)))
        except InvalidToken as e:
            raise ExternalDependencyMissing("vault key mismatch") from e

    async def revoke(self, conn: AsyncConnection, ref: str) -> None:
        await conn.execute(text("UPDATE vault_secrets SET revoked_at = now(), ciphertext = '\\x00' WHERE ref = :r"), {"r": ref})


def get_vault() -> LocalVault:
    return LocalVault()


def generate_master_key() -> str:
    return Fernet.generate_key().decode()
