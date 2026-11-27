"""Process-isolated Python execution with resource limits.

POSIX (container): setrlimit for address space, CPU seconds, file size, open files and process count; new session.
Windows (dev): a Job Object with process-memory limit, active-process limit 1 and kill-on-close.
Both: scrubbed environment (no secrets), per-run temp workdir deleted afterwards, wall-clock timeout, output caps,
PEP 578 audit-hook guard (runner_prelude.py) for network / spawn / FFI / filesystem.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PRELUDE = Path(__file__).with_name("runner_prelude.py")
MAX_OUTPUT = 64_000
MAX_FILE_BYTES = 5_000_000


@dataclass
class ExecRequest:
    code: str
    inputs: dict[str, Any] = field(default_factory=dict)  # JSON-able values exposed as INPUTS
    files: dict[str, str] = field(default_factory=dict)  # name -> base64 content placed in workdir/in/
    timeout_s: float = 20.0
    memory_mb: int = 512
    cpu_s: int = 15


@dataclass
class ExecResult:
    execution_id: str
    ok: bool
    exit_code: int | None
    result: Any
    stdout: str
    stderr: str
    duration_ms: int
    code_sha256: str
    violation: str | None = None
    timed_out: bool = False
    files: dict[str, str] = field(default_factory=dict)
    limits: dict[str, Any] = field(default_factory=dict)
    isolation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _posix_limits(memory_mb: int, cpu_s: int):  # pragma: no cover - exercised in the Linux container
    import resource

    def apply() -> None:
        os.setsid()
        resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 1024 * 1024,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_BYTES * 4,) * 2)
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    return apply


def _windows_job(proc: subprocess.Popen, memory_mb: int) -> Any:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class IO_COUNTERS(ctypes.Structure):  # noqa: N801
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class EXT(ctypes.Structure):
        _fields_ = [("Basic", BASIC), ("Io", IO_COUNTERS), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    job = k32.CreateJobObjectW(None, None)
    info = EXT()
    # KILL_ON_JOB_CLOSE 0x2000 | PROCESS_MEMORY 0x100 | ACTIVE_PROCESS 0x8 | DIE_ON_UNHANDLED_EXCEPTION 0x400
    info.Basic.LimitFlags = 0x2000 | 0x100 | 0x8 | 0x400
    info.Basic.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = memory_mb * 1024 * 1024
    k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    handle = k32.OpenProcess(0x1F0FFF, False, proc.pid)
    k32.AssignProcessToJobObject(job, handle)
    k32.CloseHandle(handle)
    return (k32, job)


def execute(req: ExecRequest) -> ExecResult:
    exec_id = uuid.uuid4().hex
    code_hash = hashlib.sha256(req.code.encode()).hexdigest()
    workdir = Path(tempfile.mkdtemp(prefix=f"ob-sbx-{exec_id[:8]}-"))
    try:
        (workdir / "main.py").write_text(req.code, encoding="utf-8")
        (workdir / "in").mkdir()
        (workdir / "out").mkdir()
        for name, b64 in req.files.items():
            safe = Path(name).name
            (workdir / "in" / safe).write_bytes(base64.b64decode(b64))
        env = {"OB_WORKDIR": str(workdir), "OB_INPUTS_JSON": json.dumps(req.inputs, default=str), "PYTHONHASHSEED": "0",
               "PYTHONDONTWRITEBYTECODE": "1", "TEMP": str(workdir), "TMP": str(workdir), "HOME": str(workdir),
               "PATH": os.path.dirname(sys.executable), "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
        if os.name == "nt":
            env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", r"C:\Windows")
        # Use the real interpreter (a venv launcher would spawn a second process, which the job limit forbids) and
        # hand the prelude the library directory explicitly because -I ignores PYTHONPATH.
        import sysconfig

        interpreter = getattr(sys, "_base_executable", None) or sys.executable
        cmd = [interpreter, "-I", "-B", str(PRELUDE), sysconfig.get_paths()["purelib"], sysconfig.get_paths()["platlib"]]
        t0 = time.monotonic()
        kwargs: dict[str, Any] = {"cwd": workdir, "env": env, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
                                  "stdin": subprocess.DEVNULL}
        if os.name == "posix":
            kwargs["preexec_fn"] = _posix_limits(req.memory_mb, req.cpu_s)
            isolation = "posix-rlimits+audit-hook" + ("+container" if os.path.exists("/.dockerenv") else "")
        else:
            kwargs["creationflags"] = 0x00000004 | 0x08000000  # CREATE_SUSPENDED | CREATE_NO_WINDOW
            isolation = "windows-job-object+audit-hook (dev process sandbox; not a strong boundary)"
        proc = subprocess.Popen(cmd, **kwargs)  # noqa: S603 - fixed argv, no shell
        job = None
        if os.name == "nt":
            job = _windows_job(proc, req.memory_mb)
            _resume(proc.pid)
        timed_out = False
        try:
            out, err = proc.communicate(timeout=req.timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            out, err = proc.communicate()
        duration = int((time.monotonic() - t0) * 1000)
        if job:
            job[0].CloseHandle(job[1])
        res_file = workdir / "__result__.json"
        payload: dict[str, Any] = {}
        if res_file.exists():
            try:
                payload = json.loads(res_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                payload = {"ok": False}
        files: dict[str, str] = {}
        total = 0
        for f in sorted((workdir / "out").glob("*")):
            if f.is_file() and total + f.stat().st_size <= MAX_FILE_BYTES:
                total += f.stat().st_size
                files[f.name] = base64.b64encode(f.read_bytes()).decode()
        ok = proc.returncode == 0 and not timed_out and payload.get("ok", False)
        return ExecResult(exec_id, ok, proc.returncode, payload.get("result"), out.decode(errors="replace")[:MAX_OUTPUT],
                          err.decode(errors="replace")[:MAX_OUTPUT], duration, code_hash, payload.get("violation"), timed_out,
                          files, {"timeout_s": req.timeout_s, "memory_mb": req.memory_mb, "cpu_s": req.cpu_s, "network": "blocked"},
                          isolation)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _resume(pid: int) -> None:
    import ctypes

    ntdll = ctypes.WinDLL("ntdll")
    k32 = ctypes.WinDLL("kernel32")
    h = k32.OpenProcess(0x1F0FFF, False, pid)
    ntdll.NtResumeProcess(h)
    k32.CloseHandle(h)
