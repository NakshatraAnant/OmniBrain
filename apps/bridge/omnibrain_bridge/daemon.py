"""OMNIBRAIN bridge daemon — runs on the owner's machine. Outbound-only mTLS WebSocket to the gateway; executes ONLY
signed task envelopes, ONLY within allow-listed folders/commands, never through a shell; prompts locally for commands
(unless explicitly configured otherwise); logs every action locally. Device key stays on the device (OS keychain when
available, else a 0600 file).

  python -m omnibrain_bridge.daemon enroll --api http://localhost:8000 --token T --name laptop --folder ~/code --command git
  python -m omnibrain_bridge.daemon run
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import os
import ssl
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import websockets
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

HOME = Path(os.environ.get("OMNIBRAIN_BRIDGE_HOME", Path.home() / ".omnibrain-bridge"))
log = logging.getLogger("omnibrain.bridge.daemon")
MAX_READ = 512_000


def _cfg() -> dict[str, Any]:
    return json.loads((HOME / "config.json").read_text())


def _save_key(pem: bytes) -> None:
    try:
        import keyring  # type: ignore

        keyring.set_password("omnibrain-bridge", "device-key", pem.decode())
        (HOME / "key.location").write_text("keyring")
        return
    except Exception:  # noqa: BLE001 - keychain unavailable → protected file
        p = HOME / "device.key"
        p.write_bytes(pem)
        try:
            p.chmod(0o600)
        except OSError:
            pass
        (HOME / "key.location").write_text("file")


def _key_path() -> Path:
    if (HOME / "key.location").read_text() == "keyring":
        import keyring  # type: ignore

        tmp = HOME / ".key.pem"
        tmp.write_text(keyring.get_password("omnibrain-bridge", "device-key"))
        return tmp
    return HOME / "device.key"


def enroll(api: str, token: str, name: str, folders: list[str], commands: list[str], prompt: bool) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])).sign(key, hashes.SHA256())
    _save_key(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    caps = {"folders": [str(Path(f).expanduser().resolve()) for f in folders], "commands": commands, "require_local_prompt": prompt}
    r = httpx.post(f"{api}/v1/bridge/enroll", json={"token": token, "name": name, "csr_pem": csr.public_bytes(serialization.Encoding.PEM).decode(),
                                                     "capabilities": caps}, timeout=30)
    r.raise_for_status()
    d = r.json()
    (HOME / "config.json").write_text(json.dumps({"api": api, "device_id": d["device_id"], "tenant_id": d["tenant_id"], **caps}, indent=1))
    print(f"enrolment requested for device {d['device_id']} — approve it in OMNIBRAIN (Settings → Bridge). Waiting…")
    while True:
        s = httpx.get(f"{api}/v1/bridge/enroll/{d['device_id']}/status", params={"tenant": d["tenant_id"]}, timeout=30).json()
        if s["status"] == "active":
            (HOME / "device.pem").write_text(s["cert_pem"])
            (HOME / "ca.pem").write_text(s["ca_pem"])
            (HOME / "task_signing.pub").write_text(s["task_signing_pub"])
            cfg = _cfg() | {"gateway": s["gateway_url"]}
            (HOME / "config.json").write_text(json.dumps(cfg, indent=1))
            print("device approved; certificate installed")
            return
        if s["status"] == "revoked":
            raise SystemExit("enrolment was rejected")
        time.sleep(2)


def _audit(entry: dict[str, Any]) -> None:
    with (HOME / "actions.log").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.time(), **entry}) + "\n")


def verify(envelope: dict[str, Any], signature: str, cfg: dict[str, Any]) -> str | None:
    pub = serialization.load_pem_public_key((HOME / "task_signing.pub").read_bytes())
    try:
        pub.verify(base64.b64decode(signature), json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode())
    except Exception:  # noqa: BLE001
        return "invalid signature"
    if envelope.get("device_id") != cfg["device_id"]:
        return "envelope addressed to another device"
    if int(envelope.get("exp", 0)) < time.time():
        return "envelope expired"
    return None


def _inside(path: str, folders: list[str]) -> Path | None:
    p = Path(path).expanduser()
    if not p.is_absolute():
        return None
    rp = p.resolve()
    for f in folders:
        fp = Path(f).resolve()
        if rp == fp or fp in rp.parents:
            return rp
    return None


def execute(env: dict[str, Any], cfg: dict[str, Any], auto_approve: bool) -> tuple[bool, dict[str, Any], bool]:
    kind, args = env["kind"], env["args"]
    if kind in ("list_dir", "read_file"):
        p = _inside(args.get("path", ""), cfg["folders"])
        if p is None:
            return False, {"error": "path outside allow-listed folders"}, True
        if kind == "list_dir":
            if not p.is_dir():
                return False, {"error": "not a directory"}, False
            return True, {"entries": [{"name": c.name, "dir": c.is_dir(), "size": c.stat().st_size if c.is_file() else None}
                                      for c in sorted(p.iterdir())[:500]]}, False
        if not p.is_file():
            return False, {"error": "not a file"}, False
        return True, {"content": p.read_bytes()[:MAX_READ].decode("utf-8", errors="replace"), "truncated": p.stat().st_size > MAX_READ}, False
    if kind == "run_command":
        cmd = args.get("command")
        if cmd not in cfg["commands"]:
            return False, {"error": "command not allow-listed"}, True
        cwd = _inside(args.get("cwd") or cfg["folders"][0], cfg["folders"]) if cfg["folders"] else None
        if cwd is None:
            return False, {"error": "cwd outside allow-listed folders"}, True
        argv = [cmd, *[str(a) for a in args.get("args", [])]]
        if cfg.get("require_local_prompt", True) and not auto_approve:
            ans = input(f"[OMNIBRAIN] run {argv} in {cwd}? [y/N] ").strip().lower()
            if ans != "y":
                return False, {"error": "declined locally"}, True
        try:
            r = subprocess.run(argv, cwd=cwd, capture_output=True, timeout=120, shell=False, check=False)  # noqa: S603 - argv, no shell
        except FileNotFoundError:
            return False, {"error": f"{cmd} not found"}, False
        return True, {"exit_code": r.returncode, "stdout": r.stdout.decode(errors="replace")[-20000:],
                      "stderr": r.stderr.decode(errors="replace")[-8000:]}, False
    return False, {"error": "unknown kind"}, True


async def run(auto_approve: bool = False) -> None:
    cfg = _cfg()
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=str(HOME / "ca.pem"))
    ctx.load_cert_chain(str(HOME / "device.pem"), str(_key_path()))
    url = cfg["gateway"].replace("https://", "wss://").rstrip("/") + "/bridge/connect"
    async with websockets.connect(url, ssl=ctx, max_size=2**22) as ws:
        log.info("connected to %s", url)
        async for msg in ws:
            data = json.loads(msg)
            if data.get("type") != "task":
                continue
            env, sig = data["envelope"], data["signature"]
            problem = verify(env, sig, cfg)
            if problem:
                _audit({"id": env.get("id"), "rejected": problem})
                await ws.send(json.dumps({"type": "result", "id": env.get("id"), "ok": False, "rejected": True, "error": problem}))
                continue
            ok, result, rejected = execute(env, cfg, auto_approve)
            _audit({"id": env["id"], "kind": env["kind"], "args": env["args"], "ok": ok, "rejected": rejected})
            await ws.send(json.dumps({"type": "result", "id": env["id"], "ok": ok, "rejected": rejected, "result": result,
                                      "error": result.get("error")}))


def main() -> None:
    ap = argparse.ArgumentParser(prog="omnibrain-bridge")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enroll")
    e.add_argument("--api", default="http://localhost:8000")
    e.add_argument("--token", required=True)
    e.add_argument("--name", required=True)
    e.add_argument("--folder", action="append", default=[])
    e.add_argument("--command", action="append", default=[])
    e.add_argument("--no-local-prompt", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("--auto-approve", action="store_true", help="skip local y/N prompts (tests only)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    if a.cmd == "enroll":
        enroll(a.api, a.token, a.name, a.folder, a.command, not a.no_local_prompt)
    else:
        asyncio.run(run(a.auto_approve))


if __name__ == "__main__":
    sys.exit(main())
