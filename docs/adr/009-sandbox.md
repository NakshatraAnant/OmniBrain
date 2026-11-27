# ADR-009: Separate computation sandbox with no default network
Status: Accepted with local deviation · 17.3, 14.10

## Decision
`apps/sandbox`: separate service. Each run is a fresh interpreter in a temp workdir with a scrubbed environment, CPU/memory/time
limits (POSIX rlimits in containers; a Windows Job Object locally) and a PEP 578 audit-hook guard blocking socket operations,
process spawning, native library loading and file access outside the workdir. In containers it sits on an internal network with a
read-only rootfs, dropped capabilities and pids/memory limits.

## Deviation
The blueprint prefers a hosted sandbox or gVisor/Firecracker. Locally (no Docker) only the process sandbox runs; it is defence in
depth, not a strong boundary. Production must use the container (+ gVisor) configuration.
