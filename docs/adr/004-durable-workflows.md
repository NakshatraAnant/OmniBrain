# ADR-004: Durable workflows — Postgres-backed first, Temporal later
Status: Accepted · 17.2.7, 14.7

## Decision
`packages/workflows/engine.py`: runs claimed with leases (`FOR UPDATE SKIP LOCKED`), replay-from-start over an activity ledger
(completed activities never re-execute), durable signals for approvals/cancel/expiry, timers, kill-switch pause at activity
boundaries, saga compensation for reversible steps. Side-effect idempotency key = run_id:activity_key, also kept in `side_effect_ledger`.

## Evidence
REL-001 / AT-6: workers hard-killed mid-run (4 kills), 100% completion, 0 duplicate side effects.

## Consequences
Fine for hundreds of runs/day; `WorkflowContext` is kept narrow so a Temporal implementation can replace it.
