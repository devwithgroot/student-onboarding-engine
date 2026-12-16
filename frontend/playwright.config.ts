import { defineConfig } from "@playwright/test";

// Runs against the docker compose stack (or any URL in E2E_BASE_URL).
export default defineConfig({
  testDir: "tests/e2e",
  timeout: 60_000,
  retries: 0,
  workers: 1, // every spec resets and shares one demo database
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173", trace: "retain-on-failure" },
});
