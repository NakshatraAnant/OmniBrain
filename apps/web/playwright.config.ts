import { defineConfig } from "@playwright/test";

/** E2E journeys against the locally running stack (python scripts/dev.py → web on :3100). */
export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 120_000,
  expect: { timeout: 60_000 },
  workers: 1,
  reporter: [["list"], ["json", { outputFile: "../../reports/e2e.json" }]],
  use: { baseURL: process.env.OMNIBRAIN_WEB_URL || "http://localhost:3100", trace: "retain-on-failure", screenshot: "only-on-failure" },
});
