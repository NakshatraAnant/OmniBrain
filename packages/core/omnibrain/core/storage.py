"""Object storage abstraction with per-tenant prefixes (17.3). Local filesystem backend for development;
S3-compatible backend for cloud. Content is addressed by sha256 for integrity and dedupe."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Protocol

from .config import get_settings
from .errors import ExternalDependencyMissing, Forbidden, NotFound


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ObjectStore(Protocol):
    def put(self, tenant_id: uuid.UUID | str, key: str, data: bytes) -> str: ...
    def get(self, uri: str, tenant_id: uuid.UUID | str) -> bytes: ...
    def delete(self, uri: str, tenant_id: uuid.UUID | str) -> None: ...


class LocalObjectStore:
    scheme = "local://"

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or get_settings().object_store_path).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, uri: str, tenant_id: uuid.UUID | str) -> Path:
        if not uri.startswith(self.scheme):
            raise NotFound("unknown storage uri")
        rel = uri[len(self.scheme):]
        if not rel.startswith(f"{tenant_id}/"):
            raise Forbidden("object outside tenant prefix")
        p = (self.root / rel).resolve()
        if self.root not in p.parents:
            raise Forbidden("path traversal")
        return p

    def put(self, tenant_id: uuid.UUID | str, key: str, data: bytes) -> str:
        safe = "/".join(part for part in key.replace("\\", "/").split("/") if part not in ("", ".", ".."))
        uri = f"{self.scheme}{tenant_id}/{safe}"
        p = self._path(uri, tenant_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return uri

    def get(self, uri: str, tenant_id: uuid.UUID | str) -> bytes:
        p = self._path(uri, tenant_id)
        if not p.exists():
            raise NotFound("object missing")
        return p.read_bytes()

    def delete(self, uri: str, tenant_id: uuid.UUID | str) -> None:
        p = self._path(uri, tenant_id)
        if p.exists():
            p.unlink()


class S3ObjectStore:
    """S3-compatible backend (AWS S3, MinIO, R2). Requires boto3 and bucket credentials from the environment."""

    scheme = "s3://"

    def __init__(self) -> None:
        s = get_settings()
        if not s.s3_bucket:
            raise ExternalDependencyMissing("OMNIBRAIN_S3_BUCKET not configured")
        try:
            import boto3  # type: ignore
        except ImportError as e:  # pragma: no cover
            raise ExternalDependencyMissing("boto3 not installed") from e
        self.bucket = s.s3_bucket
        self.client = boto3.client("s3", endpoint_url=s.s3_endpoint)

    def put(self, tenant_id: uuid.UUID | str, key: str, data: bytes) -> str:
        k = f"{tenant_id}/{key.lstrip('/')}"
        self.client.put_object(Bucket=self.bucket, Key=k, Body=data, ServerSideEncryption="AES256")
        return f"{self.scheme}{self.bucket}/{k}"

    def _key(self, uri: str, tenant_id: uuid.UUID | str) -> str:
        k = uri[len(self.scheme) + len(self.bucket) + 1:]
        if not k.startswith(f"{tenant_id}/"):
            raise Forbidden("object outside tenant prefix")
        return k

    def get(self, uri: str, tenant_id: uuid.UUID | str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=self._key(uri, tenant_id))["Body"].read()

    def delete(self, uri: str, tenant_id: uuid.UUID | str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(uri, tenant_id))


_store: ObjectStore | None = None


def get_store() -> ObjectStore:
    global _store
    if _store is None:
        _store = S3ObjectStore() if get_settings().object_store == "s3" else LocalObjectStore()
    return _store
