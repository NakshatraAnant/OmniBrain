import { defineConfig } from "vitest/config";

// Unit tests only; Playwright journeys under tests/e2e are run by `pnpm e2e`.
export default defineConfig({ test: { include: ["tests/unit/**/*.test.ts"], environment: "node" } });
