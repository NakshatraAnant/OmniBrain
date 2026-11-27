"""Create a local .env with freshly generated development secrets (vault master key, sandbox token, VAPID keys).
Never commits secrets: .env is git-ignored. Existing values are preserved."""

from __future__ import annotations

import base64
import secrets
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"


def vapid() -> tuple[str, str]:
    k = ec.generate_private_key(ec.SECP256R1())
    priv = base64.urlsafe_b64encode(k.private_numbers().private_value.to_bytes(32, "big")).rstrip(b"=").decode()
    pub = base64.urlsafe_b64encode(k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)).rstrip(b"=").decode()
    return pub, priv


def main() -> None:
    existing: dict[str, str] = {}
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                existing[k.strip()] = v.strip()
    base = (ROOT / ".env.example").read_text().splitlines()
    pub, priv = vapid()
    generated = {"OMNIBRAIN_VAULT_MASTER_KEY": Fernet.generate_key().decode(), "OMNIBRAIN_SANDBOX_TOKEN": secrets.token_urlsafe(32),
                 "OMNIBRAIN_VAPID_PUBLIC_KEY": pub, "OMNIBRAIN_VAPID_PRIVATE_KEY": priv,
                 "WEBHOOK_SECRET_META_ADS": secrets.token_urlsafe(24), "WEBHOOK_SECRET_HUBSPOT": secrets.token_urlsafe(24)}
    out = []
    for line in base:
        if "=" in line and not line.strip().startswith("#"):
            k = line.split("=", 1)[0].strip()
            if k in existing:
                out.append(f"{k}={existing[k]}")
                continue
            if k in generated:
                out.append(f"{k}={generated[k]}")
                continue
        out.append(line)
    ENV.write_text("\n".join(out) + "\n")
    print(f"wrote {ENV} (secrets generated locally; file is git-ignored)")


if __name__ == "__main__":
    main()
