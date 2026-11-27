# ADR-001: Modular monolith (Python/FastAPI) + Next.js PWA
Status: Accepted (2026-11-26) · Blueprint 17.2.1, 17.2.2, 17.12

## Context
Single owner, v1; the blueprint recommends a modular monolith with separately deployed web, api, worker, sandbox and bridge.

## Decision
One Python codebase with package boundaries (`packages/core|policy|tools|retrieval|memory|orchestrator|workflows|evals|models|observability|specialists`),
deployed as api / worker / bridge-gateway processes from one image; the sandbox is a separate service and image; the web app is
Next.js 15 App Router (TypeScript strict) that proxies `/api/*` to FastAPI so cookies stay same-site.

## Consequences
Simple operations and one schema. Boundaries are conventions (no import linter yet). Two languages across the stack.
