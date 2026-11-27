# Executed inside the sandboxed child interpreter before user code (python -I -S runner.py).
# Defence-in-depth guard via PEP 578 audit hooks: blocks network, process spawning, native FFI and file access
# outside the per-run working directory / interpreter install. In production the container boundary
# (no network namespace egress, read-only rootfs, seccomp, gVisor) is the primary control; this hook is the
# secondary control and the only one available in the Windows dev process sandbox.
import contextlib
import json
import os
import sys

for _p in sys.argv[1:]:
    if _p and _p not in sys.path:
        sys.path.append(_p)
_WORKDIR = os.path.realpath(os.environ["OB_WORKDIR"])
_ALLOWED_READ = [os.path.realpath(p) for p in {sys.prefix, sys.base_prefix, sys.exec_prefix, *sys.path} if p]
_BLOCKED_EVENTS = {
    "socket.__new__", "socket.connect", "socket.bind", "socket.socketpair", "socket.getaddrinfo", "socket.sendto", "socket.gethostbyname",
    "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "os.startfile",
    "ctypes.dlopen", "ctypes.dlsym", "ctypes.cdata", "winreg.CreateKey", "winreg.SetValue", "winreg.DeleteKey", "winreg.DeleteValue", "os.kill", "os.putenv", "os.unsetenv",
    "webbrowser.open", "urllib.Request", "http.client.connect", "ftplib.connect", "smtplib.connect", "os.chmod", "os.symlink",
}
# socket/ssl may be imported (pandas/scipy import them) but every socket operation, including creation, is blocked.
_BLOCKED_MODULES = {"_winapi", "multiprocessing"}  # ctypes importable (pandas needs it); dlopen/dlsym blocked


class SandboxViolation(Exception):
    pass


def _inside(path, roots):
    try:
        rp = os.path.realpath(os.fsdecode(path))
    except (TypeError, ValueError):
        return False
    return any(rp == r or rp.startswith(r + os.sep) for r in roots)


def _hook(event, args):
    if event in _BLOCKED_EVENTS:
        raise SandboxViolation(f"blocked operation: {event}")
    if event == "import" and args and args[0] and args[0].split(".")[0] in _BLOCKED_MODULES:
        raise SandboxViolation(f"blocked import: {args[0]}")
    if event == "open":
        path, mode = args[0], (args[1] or "r")
        if isinstance(path, int) or str(path).lower() in ("nul", os.devnull.lower(), "/dev/null"):
            return
        writing = any(c in str(mode) for c in "wax+")
        if writing and not _inside(path, [_WORKDIR]):
            raise SandboxViolation(f"write outside sandbox workdir: {path}")
        if not writing and not _inside(path, [_WORKDIR, *_ALLOWED_READ]):
            raise SandboxViolation(f"read outside allowed paths: {path}")
    if event in ("os.remove", "os.rename", "os.rmdir", "os.mkdir", "shutil.rmtree") and args and not _inside(args[0], [_WORKDIR]):
        raise SandboxViolation(f"{event} outside sandbox workdir")


# Pre-import the numeric stack before the hook so user code gets it without needing blocked primitives.
_PRELOAD = ("math", "statistics", "decimal", "fractions", "json", "csv", "datetime", "itertools", "collections", "random")
for _m in _PRELOAD:
    __import__(_m)
for _m in ("numpy",):
    with contextlib.suppress(Exception):  # optional: preload if it imports cleanly (a broken DLL raises OSError, not ImportError)
        __import__(_m)

sys.addaudithook(_hook)
os.chdir(_WORKDIR)
_ns = {"__name__": "__main__", "INPUTS": json.loads(os.environ.get("OB_INPUTS_JSON", "{}"))}
with open(os.path.join(_WORKDIR, "main.py"), encoding="utf-8") as _f:
    _code = compile(_f.read(), "main.py", "exec")
try:
    exec(_code, _ns)  # noqa: S102  # nosec B102 - the sandboxed execution point (isolated process, guard installed)
    _result = _ns.get("RESULT")
    with open(os.path.join(_WORKDIR, "__result__.json"), "w", encoding="utf-8") as _f:
        json.dump({"ok": True, "result": _result}, _f, default=str)
except SandboxViolation as e:
    with open(os.path.join(_WORKDIR, "__result__.json"), "w", encoding="utf-8") as _f:
        json.dump({"ok": False, "violation": str(e)}, _f)
    sys.exit(3)
