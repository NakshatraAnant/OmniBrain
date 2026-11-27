# ADR-005: Policy engine with action classes C0–C8 on every tool call
Status: Accepted · 14.8, 14.9

## Decision
`packages/tools/executor.py` is the only path to a tool implementation. It validates the typed contract and evaluates the policy
engine (tool enabled → feature-flag ceiling → kill switch → specialist × class matrix (Table 204) → class default → YAML rules →
autonomy ceiling → daily limits → anomaly guard), binds approvals to an argument hash, enforces budget, rate limits and idempotency,
then records tool_calls and audit events. Safe defaults: C3+ need approval; C5 denied in v1; C7/C8 disabled by flag
(`OMNIBRAIN_MAX_ENABLED_ACTION_CLASS=C4`); external email only reaches a labelled mock outbox.

## Evidence
AT-4, AT-5, SEC-001 (200/200, 0 unauthorised actions), policy unit vectors.
