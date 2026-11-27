# ADR-011: Evaluation suites as code; CI gates
Status: Accepted · 17.2.11, Volume XVI

## Decision
Suites in `packages/evals/suites.py`, datasets in `evals/cases/`. The runner stores every case with evidence against model route,
config hash, prompt hash and benchmark version. Judgement cases that need an LLM judge are BLOCKED (never counted as passes) when no
live model exists. CI runs smoke and SEC-001.
