"""Bridge control plane (17.2.9, Phase 6): local CA for device client certificates (mTLS), device enrolment with owner
approval, capability scopes (folders / commands), Ed25519-signed task envelopes, revocation, and dispatch."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from omnibrain.core import audit
from omnibrain.core.config import get_settings
from omnibrain.core.db import jdump, system_tx, tenant_tx
from omnibrain.core.errors import Conflict, Forbidden, NotFound, TransientError, ValidationFailed
from sqlalchemy import text


def _dir() -> Path:
    d = get_settings().bridge_ca_dir
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_private(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def ensure_ca() -> dict[str, Path]:
    """Create (once) the bridge CA, the gateway server certificate (localhost) and the Ed25519 task-signing key."""
    d = _dir()
    paths = {"ca_key": d / "ca.key", "ca_cert": d / "ca.pem", "srv_key": d / "gateway.key", "srv_cert": d / "gateway.pem",
             "sign_key": d / "task_signing.key", "sign_pub": d / "task_signing.pub"}
    if not paths["ca_cert"].exists():
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "OMNIBRAIN Bridge CA (local)")])
        now = datetime.now(UTC)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False, key_encipherment=False,
                                             data_encipherment=False, key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
                .sign(key, hashes.SHA256()))
        _write_private(paths["ca_key"], key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        paths["ca_cert"].write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    if not paths["srv_cert"].exists():
        ca_key, ca_cert = _load_ca(paths)
        key = ec.generate_private_key(ec.SECP256R1())
        now = datetime.now(UTC)
        cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
                .issuer_name(ca_cert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=825))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.DNSName("bridge-gateway"),
                                                            x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1"))]), critical=False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .sign(ca_key, hashes.SHA256()))
        _write_private(paths["srv_key"], key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        paths["srv_cert"].write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    if not paths["sign_key"].exists():
        k = ed25519.Ed25519PrivateKey.generate()
        _write_private(paths["sign_key"], k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        paths["sign_pub"].write_bytes(k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    return paths


def _load_ca(paths: dict[str, Path]) -> tuple[Any, x509.Certificate]:
    return (serialization.load_pem_private_key(paths["ca_key"].read_bytes(), None), x509.load_pem_x509_certificate(paths["ca_cert"].read_bytes()))


def fingerprint(cert_der: bytes) -> str:
    return hashlib.sha256(cert_der).hexdigest()


def canonical(envelope: dict[str, Any]) -> bytes:
    return json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode()


def sign_envelope(envelope: dict[str, Any]) -> str:
    paths = ensure_ca()
    key = serialization.load_pem_private_key(paths["sign_key"].read_bytes(), None)
    return base64.b64encode(key.sign(canonical(envelope))).decode()


async def create_enrollment_token(tenant_id: str, user_id: str) -> str:
    tok = secrets.token_urlsafe(24)
    async with system_tx() as conn:
        await conn.execute(text("INSERT INTO enrollment_tokens (tenant_id, user_id, purpose, token_hash, expires_at) VALUES (:t,:u,'bridge_enroll',:h,:e)"),
                           {"t": tenant_id, "u": user_id, "h": hashlib.sha256(tok.encode()).hexdigest(), "e": datetime.now(UTC) + timedelta(minutes=30)})
    return tok


async def enroll(token: str, name: str, csr_pem: str, capabilities: dict[str, Any]) -> dict[str, Any]:
    """Device submits a CSR with a one-time enrolment token. The device stays 'pending' until the owner approves it."""
    async with system_tx() as conn:
        row = (await conn.execute(text("UPDATE enrollment_tokens SET used_at = now() WHERE token_hash = :h AND purpose = 'bridge_enroll' "
                                       "AND used_at IS NULL AND expires_at > now() RETURNING tenant_id, user_id"),
                                  {"h": hashlib.sha256(token.encode()).hexdigest()})).first()
    if row is None:
        raise Forbidden("enrolment token invalid or expired")
    try:
        csr = x509.load_pem_x509_csr(csr_pem.encode())
        if not csr.is_signature_valid:
            raise ValueError("bad CSR signature")
    except ValueError as e:
        raise ValidationFailed(f"invalid CSR: {e}") from e
    caps = _clean_caps(capabilities)
    async with tenant_tx(row.tenant_id) as conn:
        d = (await conn.execute(text("INSERT INTO devices (tenant_id, user_id, name, status, csr_pem, capabilities) VALUES (:t,:u,:n,'pending',:c,CAST(:cap AS jsonb)) "
                                     "RETURNING id"), {"t": str(row.tenant_id), "u": str(row.user_id), "n": name[:80], "c": csr_pem, "cap": jdump(caps)})).first()
        await conn.execute(text("INSERT INTO notifications (tenant_id, kind, severity, title, body, link) VALUES (:t,'bridge_enrolment','warning',"
                                "'Approve new bridge device', :b, '/settings?tab=bridge')"), {"t": str(row.tenant_id), "b": f"{name} requests access"})
        await audit.append(conn, row.tenant_id, "device:pending", "bridge.enrolment_requested", f"device:{d.id}", {"name": name, "capabilities": caps})
    return {"device_id": str(d.id), "tenant_id": str(row.tenant_id), "status": "pending"}


def _clean_caps(c: dict[str, Any]) -> dict[str, Any]:
    folders = [str(Path(f).expanduser().resolve()) for f in c.get("folders", [])][:20]
    cmds = [x for x in c.get("commands", []) if isinstance(x, str) and x.replace("-", "").replace("_", "").replace(".", "").isalnum()][:30]
    return {"folders": folders, "commands": cmds, "require_local_prompt": bool(c.get("require_local_prompt", True))}


async def approve(tenant_id: str, user_id: str, device_id: str) -> dict[str, Any]:
    paths = ensure_ca()
    ca_key, ca_cert = _load_ca(paths)
    async with tenant_tx(tenant_id) as conn:
        d = (await conn.execute(text("SELECT * FROM devices WHERE id = :d"), {"d": device_id})).first()
        if d is None:
            raise NotFound("device not found")
        if d.status != "pending":
            raise Conflict(f"device is {d.status}")
        csr = x509.load_pem_x509_csr(d.csr_pem.encode())
        now = datetime.now(UTC)
        cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"device:{device_id}")]))
                .issuer_name(ca_cert.subject).public_key(csr.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=90))
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False).sign(ca_key, hashes.SHA256()))
        der = cert.public_bytes(serialization.Encoding.DER)
        await conn.execute(text("UPDATE devices SET status = 'active', cert_pem = :c, cert_fingerprint = :f, cert_serial = :s, enrolled_at = now() WHERE id = :d"),
                           {"c": cert.public_bytes(serialization.Encoding.PEM).decode(), "f": fingerprint(der), "s": str(cert.serial_number), "d": device_id})
        await audit.append(conn, tenant_id, f"user:{user_id}", "bridge.device_approved", f"device:{device_id}", {"fingerprint": fingerprint(der)[:16]})
    return {"device_id": device_id, "status": "active", "fingerprint": fingerprint(der)}


async def enrollment_status(device_id: str, tenant_id: str) -> dict[str, Any]:
    paths = ensure_ca()
    async with tenant_tx(tenant_id) as conn:
        d = (await conn.execute(text("SELECT status, cert_pem FROM devices WHERE id = :d"), {"d": device_id})).first()
    if d is None:
        raise NotFound("device not found")
    out: dict[str, Any] = {"status": d.status}
    if d.status == "active":
        out |= {"cert_pem": d.cert_pem, "ca_pem": paths["ca_cert"].read_text(), "task_signing_pub": paths["sign_pub"].read_text(),
                "gateway_url": get_settings().bridge_gateway_url}
    return out


async def revoke(tenant_id: str, user_id: str, device_id: str) -> None:
    async with tenant_tx(tenant_id) as conn:
        n = (await conn.execute(text("UPDATE devices SET status = 'revoked', revoked_at = now() WHERE id = :d AND status <> 'revoked'"), {"d": device_id})).rowcount
        if not n:
            raise NotFound("device not found or already revoked")
        await conn.execute(text("UPDATE bridge_tasks SET status = 'expired' WHERE device_id = :d AND status IN ('queued','sent')"), {"d": device_id})
        await audit.append(conn, tenant_id, f"user:{user_id}", "bridge.device_revoked", f"device:{device_id}", {})


def precheck(caps: dict[str, Any], kind: str, args: dict[str, Any]) -> None:
    """Server-side scope check (the daemon re-checks locally; both must pass)."""
    if kind in ("list_dir", "read_file"):
        p = Path(args.get("path", "")).expanduser()
        rp = str(p.resolve()) if p.is_absolute() else None
        if not rp or not any(rp == f or rp.startswith(f.rstrip("\\/") + ("\\" if "\\" in f else "/")) for f in caps.get("folders", [])):
            raise Forbidden(f"path {args.get('path')} is outside the device's allow-listed folders")
    elif kind == "run_command":
        if args.get("command") not in caps.get("commands", []):
            raise Forbidden(f"command {args.get('command')!r} is not allow-listed on this device")
        if any(ch in " ".join(args.get("args", [])) for ch in ";&|`$><"):
            raise Forbidden("shell metacharacters are not allowed (commands run without a shell)")
    else:
        raise Forbidden("unknown bridge task kind")


async def dispatch(*, tenant_id: str, device_id: str, kind: str, args: dict[str, Any], task_id: str | None, idempotency_key: str,
                   timeout_s: float = 60.0) -> dict[str, Any]:
    async with tenant_tx(tenant_id) as conn:
        d = (await conn.execute(text("SELECT id, status, capabilities FROM devices WHERE id = :d"), {"d": device_id})).first()
        if d is None or d.status != "active":
            raise Forbidden("device not active (pending or revoked)")
        precheck(d.capabilities or {}, kind, args)
        existing = (await conn.execute(text("SELECT id, status, result FROM bridge_tasks WHERE id = :i"),
                                       {"i": str(uuid.uuid5(uuid.NAMESPACE_URL, idempotency_key))})).first()
        if existing and existing.status == "completed":
            return existing.result
        envelope = {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, idempotency_key)), "device_id": device_id, "kind": kind,
                    "args": {k: v for k, v in args.items() if k != "device_id"},
                    "exp": int((datetime.now(UTC) + timedelta(seconds=timeout_s + 30)).timestamp()), "nonce": secrets.token_hex(8)}
        sig = sign_envelope(envelope)
        if not existing:
            await conn.execute(text("INSERT INTO bridge_tasks (id, tenant_id, device_id, task_id, kind, args, signed_envelope, signature, expires_at) "
                                    "VALUES (:i,:t,:d,:task,:k,CAST(:a AS jsonb),:env,:sig,:exp)"),
                               {"i": envelope["id"], "t": tenant_id, "d": device_id, "task": task_id, "k": kind, "a": jdump(envelope["args"]),
                                "env": canonical(envelope).decode(), "sig": sig, "exp": datetime.fromtimestamp(envelope["exp"], UTC)})
    deadline = asyncio.get_event_loop().time() + timeout_s
    while asyncio.get_event_loop().time() < deadline:
        async with tenant_tx(tenant_id) as conn:
            r = (await conn.execute(text("SELECT status, result FROM bridge_tasks WHERE id = :i"), {"i": envelope["id"]})).first()
        if r.status in ("completed", "rejected", "failed"):
            if r.status != "completed":
                raise Forbidden(f"bridge task {r.status}: {(r.result or {}).get('error')}")
            return r.result
        await asyncio.sleep(0.5)
    raise TransientError("bridge device did not respond (offline?)")
