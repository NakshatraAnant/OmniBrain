# ADR-010: Outbound-only mTLS bridge for local access
Status: Accepted · 17.2.9

## Decision
The daemon connects out over WebSocket with a device client certificate issued by a local CA after owner approval; the gateway
authenticates by certificate fingerprint; tasks are Ed25519-signed envelopes with expiry; the daemon re-checks folder/command
allow-lists, runs argv without a shell, prompts locally and logs. Revocation drops the connection and refuses reconnection.

## Evidence
tests/security/test_bridge.py.
