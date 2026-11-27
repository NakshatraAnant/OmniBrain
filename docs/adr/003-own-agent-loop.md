# ADR-003: Own the agent loop; frameworks behind interfaces
Status: Accepted · 17.2.5, 17.2.6

## Decision
The orchestrator is OMNIBRAIN's own code: interpret → plan (structured, schema-validated, deterministic fallback) → governed tool
steps → draft → verify → one revision → escalate. Model access goes through a thin `ModelClient` with an Anthropic adapter (official
SDK), an OpenAI adapter and a labelled deterministic MOCK; routes per task class in `config/model_routes.yaml` (primary + fallback).

## Consequences
No hidden prompts or framework lock-in; the loop is ours to maintain. Without provider keys all model output is mock and labelled.
