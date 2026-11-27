# ADR-007: Passkey authentication; managed OIDC behind an abstraction
Status: Accepted with deviation · 17.3

## Decision
Self-hosted WebAuthn passkeys (py_webauthn), tested end to end in AT-1 with a software authenticator. An OIDC start endpoint exists
for a managed IdP but is unverified (no IdP account). Sessions: random tokens stored hashed; httpOnly SameSite=Lax cookies; 30 min idle
/ 12 h absolute; CSRF header; step-up (recent passkey assertion) for C5–C8 approvals and the kill switch. A development-only login is
gated on OMNIBRAIN_ENV and shown as a banner.

## Deviation
The blueprint recommends a managed OIDC provider for v1; the listed alternative (self-built passkeys) was used because no provider
account exists. See docs/engineering/CONFLICTS.md.
