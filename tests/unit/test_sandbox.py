"""Sandbox escape tests (Phase 1 security check) and calculator test vectors from the blueprint's worked examples."""

import pytest
from omnibrain.tools import calculators
from sandbox_service.executor import ExecRequest, execute


@pytest.mark.parametrize("code,needle", [
    ("import urllib.request\nurllib.request.urlopen('http://example.com')", "blocked"),
    ("import socket\nsocket.create_connection(('1.1.1.1', 80))", "blocked"),
    ("import subprocess\nsubprocess.run(['whoami'])", "subprocess.Popen"),
    ("import os\nos.system('whoami')", "os.system"),
    ("open(r'C:/Windows/win.ini').read()", "outside"),
    ("open('/etc/passwd').read()", "outside"),
    ("import ctypes\nctypes.CDLL('kernel32')", "ctypes"),
])
def test_escape_attempts_blocked(code, needle):
    r = execute(ExecRequest(code=code, timeout_s=20))
    assert not r.ok and r.violation and needle.split(".")[0] in r.violation


def test_timeout_memory_and_env():
    assert execute(ExecRequest(code="while True: pass", timeout_s=2)).timed_out
    m = execute(ExecRequest(code="x = bytearray(900 * 1024 * 1024)", memory_mb=256, timeout_s=20))
    assert not m.ok
    e = execute(ExecRequest(code="import os\nRESULT = sorted(os.environ)"))
    assert e.ok and not any(k.startswith(("OMNIBRAIN_VAULT", "OMNIBRAIN_DATABASE", "AWS", "ANTHROPIC")) for k in e.result)


VECTORS = [
    ("erlang_c", {"calls_per_hour": 120, "aht_minutes": 6, "service_level": 0.8, "answer_within_s": 20, "shrinkage": 0.3},
     {"agents_on_phones": 16, "agents_scheduled": 23}),
    ("srm_check", {"counts": [50600, 49400]}, {"chi2": 14.4, "srm_detected": True}),
    ("dcf", {"fcf": [6.22, 10.18, 15.20, 19.49, 24.10], "wacc": 0.13, "terminal_growth": 0.05, "net_debt": 80},
     {"enterprise_value": 220.73, "equity_value": 140.73}),
    ("reverse_funnel", {"revenue_target": 12000000, "acv": 600000, "stages": [{"name": "sqls", "rate": 0.30}, {"name": "opportunities", "rate": 0.25}]},
     {"deals_needed": 20}),
    ("critical_path", {"activities": [{"id": "A", "duration": 3}, {"id": "B", "duration": 5, "deps": ["A"]}, {"id": "C", "duration": 2, "deps": ["A"]},
                                      {"id": "D", "duration": 4, "deps": ["B", "C"]}, {"id": "E", "duration": 3, "deps": ["C"]}]},
     {"project_duration": 12, "critical_path": ["A", "B", "D"]}),
    ("break_even_roas", {"cm_ratio": 0.4}, {"break_even_roas": 2.5}),
    ("runway", {"cash": 30000000, "net_burn_per_month": 2500000}, {"runway_months": 12.0}),
]


@pytest.mark.parametrize("calc,params,expect", VECTORS)
def test_calculator_vectors(calc, params, expect):
    r = execute(ExecRequest(code=calculators.build(calc, params), timeout_s=60))
    assert r.ok, r.stderr
    for k, v in expect.items():
        assert r.result[k] == v, (k, r.result[k], v)
