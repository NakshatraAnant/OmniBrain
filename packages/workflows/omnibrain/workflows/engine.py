"""Postgres-backed durable workflow engine (ADR-004; 17.2.7 prototype option; 14.7 reliability mechanics).

- Runs are claimed with leases (FOR UPDATE SKIP LOCKED inside wf_claim); a crashed worker's lease expires and
  another worker resumes the run.
- Workflow functions are replayed from the start on resume; every non-deterministic operation is an *activity*
  whose result is stored in workflow_activities (unique per run+key). Completed activities are never re-executed.
- Side-effect activities receive an idempotency key = "<run_id>:<activity_key>" which tools also record in
  side_effect_ledger, so a crash between the external call and the ledger update cannot cause a duplicate.
- Durable waits (approvals) suspend the run until a signal or timer; kill switch pauses at the next activity
  boundary; cancellation runs compensations for completed reversible activities in reverse order.

The interface (WorkflowContext / start / signal) is kept narrow so a Temporal implementation can replace it.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import socket
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from omnibrain.core.db import jdump, system_tx, tenant_tx
from omnibrain.observability.logging import get_logger
from sqlalchemy import text

log = get_logger("omnibrain.workflows")


class Suspend(Exception):  # noqa: N818 - control-flow signal, not an error
    def __init__(self, until: datetime, reason: str) -> None:
        super().__init__(reason)
        self.until, self.reason = until, reason


class Paused(Exception):  # noqa: N818
    pass


class Cancelled(Exception):  # noqa: N818
    def __init__(self, reason: str = "cancelled") -> None:
        super().__init__(reason)
        self.reason = reason


class LeaseLost(Exception):  # noqa: N818
    pass


class ActivityFailed(Exception):
    def __init__(self, key: str, message: str, retryable: bool = False) -> None:
        super().__init__(f"activity {key} failed: {message}")
        self.key, self.message, self.retryable = key, message, retryable


WorkflowFn = Callable[["WorkflowContext"], Awaitable[Any]]
CompensationFn = Callable[["WorkflowContext", dict[str, Any]], Awaitable[None]]
_compensators: dict[str, CompensationFn] = {}


def register_compensation(name: str, fn: CompensationFn) -> None:
    _compensators[name] = fn


class WorkflowContext:
    def __init__(self, run: dict[str, Any], worker_id: str) -> None:
        self.run_id: str = str(run["id"])
        self.tenant_id: str = str(run["tenant_id"])
        self.company_id: str | None = str(run["company_id"]) if run["company_id"] else None
        self.task_id: str | None = str(run["task_id"]) if run["task_id"] else None
        self.input: dict[str, Any] = run["input"] or {}
        self.origin: str = run.get("origin", "user")
        self.worker_id = worker_id
        self.replayed = 0
        self.executed = 0

    def idempotency_key(self, activity_key: str) -> str:
        return f"{self.run_id}:{activity_key}"

    async def _boundary_checks(self) -> None:
        async with tenant_tx(self.tenant_id) as conn:
            ks = (await conn.execute(text(
                "SELECT 1 FROM kill_switches WHERE tenant_id = :t AND active AND (company_id IS NULL OR company_id IS NOT DISTINCT FROM :c) LIMIT 1"),
                {"t": self.tenant_id, "c": self.company_id})).first()
            cancel = (await conn.execute(text(
                "SELECT id, payload FROM workflow_signals WHERE run_id = :r AND name = 'cancel' ORDER BY id LIMIT 1"),
                {"r": self.run_id})).first()
        if cancel is not None:
            raise Cancelled((cancel.payload or {}).get("reason", "cancelled by user"))
        if ks is not None:
            raise Paused()

    async def activity(self, key: str, fn: Callable[[], Awaitable[Any]], *, kind: str = "activity", side_effect: bool = False,
                       retries: int = 3, timeout_s: float = 60.0, compensation: dict[str, Any] | None = None,
                       retry_on: tuple[type[BaseException], ...] = (TimeoutError, ConnectionError)) -> Any:
        async with tenant_tx(self.tenant_id) as conn:
            row = (await conn.execute(text(
                "SELECT status, result, error FROM workflow_activities WHERE run_id = :r AND activity_key = :k"),
                {"r": self.run_id, "k": key})).first()
        if row is not None and row.status == "completed":
            self.replayed += 1
            return row.result
        await self._boundary_checks()
        async with tenant_tx(self.tenant_id) as conn:
            await conn.execute(text(
                "INSERT INTO workflow_activities (tenant_id, run_id, activity_key, kind, side_effect, status, attempts, compensation) "
                "VALUES (:t, :r, :k, :kind, :se, 'started', 0, CAST(:comp AS jsonb)) "
                "ON CONFLICT (run_id, activity_key) DO UPDATE SET status = 'started', started_at = now()"),
                {"t": self.tenant_id, "r": self.run_id, "k": key, "kind": kind, "se": side_effect,
                 "comp": jdump(compensation) if compensation else None})
        last: BaseException | None = None
        for attempt in range(retries):
            try:
                async with tenant_tx(self.tenant_id) as conn:
                    await conn.execute(text("UPDATE workflow_activities SET attempts = attempts + 1 WHERE run_id = :r AND activity_key = :k"),
                                       {"r": self.run_id, "k": key})
                result = await asyncio.wait_for(fn(), timeout=timeout_s)
                async with tenant_tx(self.tenant_id) as conn:
                    await conn.execute(text(
                        "UPDATE workflow_activities SET status = 'completed', result = CAST(:res AS jsonb), ended_at = now(), error = NULL "
                        "WHERE run_id = :r AND activity_key = :k"),
                        {"r": self.run_id, "k": key, "res": jdump(result)})
                    await conn.execute(text("UPDATE workflow_runs SET checkpoint = jsonb_set(checkpoint, '{last_activity}', to_jsonb(CAST(:k AS text))), "
                                            "updated_at = now() WHERE id = :r"), {"r": self.run_id, "k": key})
                self.executed += 1
                return json.loads(jdump(result))
            except (Suspend, Paused, Cancelled, LeaseLost):
                raise
            except retry_on as e:  # transient → exponential backoff with jitter (14.7)
                last = e
                await asyncio.sleep(min(60.0, 2 ** attempt) * 0.25 + random.random() * 0.1)
            except Exception as e:  # noqa: BLE001 - recorded and re-raised as ActivityFailed
                last = e
                break
        async with tenant_tx(self.tenant_id) as conn:
            await conn.execute(text(
                "UPDATE workflow_activities SET status = 'failed', error = :e, ended_at = now() WHERE run_id = :r AND activity_key = :k"),
                {"r": self.run_id, "k": key, "e": f"{type(last).__name__}: {last}"[:2000]})
        raise ActivityFailed(key, f"{type(last).__name__}: {last}", retryable=isinstance(last, retry_on)) from last

    async def wait_signal(self, name: str, timeout_at: datetime) -> dict[str, Any] | None:
        """Durable wait. Returns the signal payload, None on timeout, or suspends the run until either happens."""
        async with tenant_tx(self.tenant_id) as conn:
            sig = (await conn.execute(text(
                "SELECT id, payload FROM workflow_signals WHERE run_id = :r AND name = :n ORDER BY id LIMIT 1"),
                {"r": self.run_id, "n": name})).first()
            if sig is not None:
                await conn.execute(text("UPDATE workflow_signals SET consumed_at = coalesce(consumed_at, now()) WHERE id = :i"),
                                   {"i": sig.id})
                return dict(sig.payload or {})
        if datetime.now(UTC) >= timeout_at:
            return None
        await self._boundary_checks()
        raise Suspend(timeout_at, f"waiting:{name}")

    async def compensate_completed(self) -> list[str]:
        async with tenant_tx(self.tenant_id) as conn:
            rows = (await conn.execute(text(
                "SELECT activity_key, compensation, result FROM workflow_activities WHERE run_id = :r AND status = 'completed' "
                "AND compensation IS NOT NULL ORDER BY ended_at DESC"), {"r": self.run_id})).all()
        done: list[str] = []
        for r in rows:
            comp = r.compensation or {}
            fn = _compensators.get(comp.get("handler", ""))
            if fn is None:
                log.warning("no compensator %s for %s", comp.get("handler"), r.activity_key)
                continue
            await fn(self, {**comp, "result": r.result})
            async with tenant_tx(self.tenant_id) as conn:
                await conn.execute(text("UPDATE workflow_activities SET status = 'compensated' WHERE run_id = :r AND activity_key = :k"),
                                   {"r": self.run_id, "k": r.activity_key})
            done.append(r.activity_key)
        return done


# ---- control plane ------------------------------------------------------------------------------------------
async def start(conn: Any, *, tenant_id: Any, workflow: str, input: dict[str, Any], company_id: Any = None, task_id: Any = None,
                origin: str = "user", deadline: datetime | None = None) -> str:
    r = await conn.execute(text(
        "INSERT INTO workflow_runs (tenant_id, company_id, task_id, workflow, input, origin, deadline_at) "
        "VALUES (:t, :c, :task, :w, CAST(:i AS jsonb), :o, :d) RETURNING id"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None, "task": str(task_id) if task_id else None,
         "w": workflow, "i": jdump(input), "o": origin, "d": deadline})
    return str(r.scalar_one())


async def signal(conn: Any, *, tenant_id: Any, run_id: Any, name: str, payload: dict[str, Any] | None = None) -> None:
    await conn.execute(text("INSERT INTO workflow_signals (tenant_id, run_id, name, payload) VALUES (:t, :r, :n, CAST(:p AS jsonb))"),
                       {"t": str(tenant_id), "r": str(run_id), "n": name, "p": jdump(payload or {})})
    await conn.execute(text(
        "UPDATE workflow_runs SET status = 'pending', next_run_at = now(), updated_at = now() WHERE id = :r AND status = 'waiting'"),
        {"r": str(run_id)})
    if name == "cancel":
        await conn.execute(text(
            "UPDATE workflow_runs SET status = 'pending', next_run_at = now(), updated_at = now() WHERE id = :r AND status = 'paused'"),
            {"r": str(run_id)})


# ---- worker -------------------------------------------------------------------------------------------------
class Worker:
    def __init__(self, workflows: dict[str, WorkflowFn], *, worker_id: str | None = None, lease_s: int = 30,
                 poll_s: float = 0.5, max_attempts: int = 5,
                 on_terminal: Callable[[WorkflowContext, str, Any], Awaitable[None]] | None = None,
                 tenant_filter: str | None = None) -> None:
        self.workflows = workflows
        self.tenant_filter = tenant_filter
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        self.lease_s, self.poll_s, self.max_attempts = lease_s, poll_s, max_attempts
        self.on_terminal = on_terminal
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def claim(self) -> dict[str, Any] | None:
        async with system_tx() as conn:
            row = (await conn.execute(text("SELECT * FROM wf_claim(:w, :l, CAST(:t AS uuid))"),
                                      {"w": self.worker_id, "l": self.lease_s, "t": self.tenant_filter})).first()
        if row is None:
            return None
        async with tenant_tx(row.tenant_id) as conn:
            run = (await conn.execute(text("SELECT * FROM workflow_runs WHERE id = :r"), {"r": str(row.run_id)})).first()
        return dict(run._mapping) if run else None

    async def _heartbeat(self, run_id: str, lost: asyncio.Event) -> None:
        while True:
            await asyncio.sleep(max(1.0, self.lease_s / 3))
            async with system_tx() as conn:
                ok = (await conn.execute(text("SELECT wf_heartbeat(:r, :w, :l)"),
                                         {"r": run_id, "w": self.worker_id, "l": self.lease_s})).scalar_one_or_none()
            if not ok:
                lost.set()
                return

    async def run_once(self) -> bool:
        run = await self.claim()
        if run is None:
            return False
        await self.execute(run)
        return True

    async def execute(self, run: dict[str, Any]) -> None:
        ctx = WorkflowContext(run, self.worker_id)
        fn = self.workflows.get(run["workflow"])
        lost = asyncio.Event()
        hb = asyncio.create_task(self._heartbeat(ctx.run_id, lost))
        status, result, error, next_at, wait_reason = "completed", None, None, None, None
        try:
            if fn is None:
                raise RuntimeError(f"unknown workflow {run['workflow']}")
            work = asyncio.create_task(fn(ctx))
            lost_wait = asyncio.create_task(lost.wait())
            done, _ = await asyncio.wait({work, lost_wait}, return_when=asyncio.FIRST_COMPLETED)
            if lost_wait in done and work not in done:
                work.cancel()
                raise LeaseLost()
            lost_wait.cancel()
            result = work.result()
        except Suspend as s:
            status, next_at, wait_reason = "waiting", s.until, s.reason
        except Paused:
            status, wait_reason = "paused", "kill_switch"
        except Cancelled as c:
            try:
                comps = await ctx.compensate_completed()
            except Exception as e:  # noqa: BLE001 - compensation failure must be visible
                comps = [f"compensation error: {e}"]
            status, result, error = "cancelled", {"compensated": comps}, c.reason
        except LeaseLost:
            log.warning("lease lost for run %s; another worker will resume", ctx.run_id)
            hb.cancel()
            return
        except Exception as e:  # noqa: BLE001 - classify: retry run or park + escalate
            error = f"{type(e).__name__}: {e}"[:2000]
            retryable = isinstance(e, ActivityFailed) and e.retryable
            if retryable and run["attempts"] < self.max_attempts:
                status, next_at = "pending", datetime.now(UTC) + timedelta(seconds=min(300, 2 ** run["attempts"]))
            else:
                status = "failed"
            log.exception("workflow %s run %s failed", run["workflow"], ctx.run_id)
        finally:
            hb.cancel()
        async with tenant_tx(ctx.tenant_id) as conn:
            await conn.execute(text(
                "UPDATE workflow_runs SET status = :s, result = CAST(:res AS jsonb), error = :e, next_run_at = coalesce(:n, next_run_at), "
                "wait_reason = :wr, lease_owner = NULL, lease_expires_at = NULL, updated_at = now() WHERE id = :r AND lease_owner = :w"),
                {"s": status, "res": jdump(result) if result is not None else None, "e": error, "n": next_at, "wr": wait_reason,
                 "r": ctx.run_id, "w": self.worker_id})
            if status == "failed":
                await conn.execute(text(
                    "INSERT INTO notifications (tenant_id, company_id, kind, severity, title, body, link) VALUES "
                    "(:t, :c, 'workflow_failed', 'warning', 'Workflow parked after failure', :b, :l)"),
                    {"t": ctx.tenant_id, "c": ctx.company_id, "b": error, "l": f"/tasks/{ctx.task_id}" if ctx.task_id else "/activity"})
        if status in ("completed", "failed", "cancelled") and self.on_terminal:
            await self.on_terminal(ctx, status, error or result)

    async def serve(self) -> None:
        log.info("worker %s started", self.worker_id)
        while not self._stop.is_set():
            try:
                worked = await self.run_once()
            except Exception:  # noqa: BLE001 - keep serving; error is logged with traceback
                log.exception("worker loop error")
                worked = False
            if not worked:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.poll_s)
                except TimeoutError:
                    pass
