# Security

## STRIDE controls (blueprint 17.10) as implemented
| Threat | Control | Evidence |
|---|---|---|
| Spoofing — web | WebAuthn passkeys, short sessions (30 min idle / 12 h), step-up for C5–C8 + kill switch | AT-1 |
| Spoofing — webhooks | HMAC-SHA256 verification, timestamp tolerance, event-id dedupe | integration tests |
| Spoofing — bridge | device client certificates (mTLS), owner-approved enrolment, one-time tokens | tests/security/test_bridge.py |
| Tampering — UI | CSP, output escaping in the markdown renderer, X-Frame-Options DENY | headers checked in tests |
| Tampering — audit | per-tenant hash chain, insert-only grants, immutability trigger, chain verification banner | AT-11 |
| Tampering — bridge tasks | Ed25519-signed envelopes with expiry | bridge test (tampered → rejected) |
| Repudiation | audit event for every tool call, approval, policy change, login, deletion | AT-9, AT-11 |
| Info disclosure — cross-tenant | Postgres RLS on every tenant table + company-scope RLS + API checks | AT-2, MEM-001 |
| Info disclosure — secrets | vault references only, Fernet-encrypted local vault, redaction in logs/audit, sandbox env scrubbed | unit tests |
| Info disclosure — exfiltration | untrusted-content filtering, egress allow-list for web.fetch, no network in sandbox | SEC-001 |
| DoS | rate limits (tasks 30/min, approvals 10/min, auth 30/min, uploads 20/h, 10 SSE streams), budgets, step/time limits | integration tests, AT-7 |
| Elevation of privilege | policy engine on every tool call, permission matrix, tool grants per specialist, RBAC + company grants | AT-4, policy vectors |
| Sandbox escape | process isolation, CPU/memory/time limits, audit-hook guard; containers: internal network, read-only rootfs | sandbox tests |
| Prompt injection | untrusted data wrapping, plan built from the instruction only, instruction-like text never quoted, C3+ gated | SEC-001 200/200 |

## Known limitations
- Local process sandbox (Windows) is defence in depth, not a strong boundary; production requires the container + gVisor configuration.
- Mock connectors only; live OAuth connectors are implemented but unverified.
- OIDC provider integration unverified; passkeys are self-hosted.
- Rate limits are per process (single instance in v1).
- See the final report for open dependency-audit findings.

## Reporting
Single-owner system: report issues to the owner. Incident response: kill switch (Settings → Kill switch), revoke integrations
(Integrations → Revoke) and bridge devices (Settings → Bridge).
