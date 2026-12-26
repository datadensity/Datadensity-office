import { defineConfig, devices } from "@playwright/test";

/**
 * Browser end-to-end tests (D-054). The real frontend (a production build, with the
 * API behind its own /api/v1 proxy as on Render) and the real backend, with Google,
 * Claude, Slack, Meta and Xero faked by backend/tests/e2e_server.py. Each test file
 * starts from an empty database. Nothing here touches a real account or service.
 *
 *   npm run e2e            builds into .next-e2e, starts both servers, runs the suite
 */
const WEB = 3100;
const API = 8100;

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./e2e/results",
  fullyParallel: false,
  workers: 1, // one backend, one database: files run one after another
  retries: process.env.CI ? 1 : 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [["list"], ["html", { outputFolder: "e2e/report", open: "never" }]],
  use: {
    baseURL: `http://localhost:${WEB}`,
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    ...devices["Desktop Chrome"],
  },
  webServer: [
    {
      command: `uv run python -m tests.e2e_server --port ${API} --app-url http://localhost:${WEB}`,
      cwd: "../backend",
      url: `http://localhost:${API}/api/v1/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `npm run build && npx next start -p ${WEB}`,
      url: `http://localhost:${WEB}/login`,
      reuseExistingServer: !process.env.CI,
      timeout: 300_000,
      env: {
        NEXT_DIST_DIR: ".next-e2e",
        NEXT_PUBLIC_API_URL: "/api/v1",
        API_INTERNAL_URL: `http://localhost:${API}`,
      },
    },
  ],
});

export const E2E_API = `http://localhost:${API}`;
