import { defineConfig } from "@playwright/test";
import { DEEP_SCRIPT } from "./e2e/deep-script";

/**
 * End-to-end test of the main flow: web app + demo shop + worker, all real, with the worker on
 * the scripted FakeClient so the test is fast, free and deterministic. Needs Postgres
 * (`npm run db:up`). Run: npm run test:e2e
 */
export default defineConfig({
  testDir: "e2e",
  testMatch: "*.e2e.ts",
  timeout: 180_000,
  reporter: [["list"]],
  use: { baseURL: "http://localhost:3000", headless: true },
  webServer: [
    { command: "npm run dev", url: "http://localhost:3000", reuseExistingServer: true, timeout: 120_000 },
    {
      command: "npm run dev -w apps/demo",
      cwd: "../..",
      url: "http://localhost:5173",
      reuseExistingServer: true,
    },
    {
      // The worker has no port to wait for: it logs "ready" when it starts polling the queue.
      command: "uv run --project ../worker worker",
      // FAKE_SCRIPT: in interactive runs the scripted agent clicks the first element, then
      // finishes, so the live browser pane has a step with an outline to show.
      env: {
        LLM_PROVIDER: "fake",
        REVIEW_PAGES: "0",
        DEV_MODE: "true",
        // A2 (D138): the click matrix adds about a minute to every crawl; these tests are about
        // the dashboard flow, and the matrix has its own tests (apps/worker/tests).
        CTA_MATRIX: "false",
        // A3 (D146): nor the 40 s idle watch of the start page.
        IDLE_WATCH_SECONDS: "0",
        FAKE_SCRIPT: '[["click", {"element_id": 1}], ["finish", {"summary": "done"}]]',
        // Run 9: deep runs play this script instead of calling a model (e2e/deep.e2e.ts).
        DEEP_SCRIPT,
      },
      wait: { stderr: /ready\./ },
      timeout: 120_000,
    },
  ],
});
