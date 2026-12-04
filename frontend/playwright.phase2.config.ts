import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  testMatch: "phase2.spec.ts",
  timeout: 60000,
  retries: 0,
  workers: 1,
  use: {
    baseURL: process.env.LUCKY_TEST_URL || "http://127.0.0.1:5175",
    headless: true,
    launchOptions: {
      executablePath: process.env.LUCKY_BROWSER_EXECUTABLE || undefined,
    },
    screenshot: "only-on-failure",
    trace: "off",
  },
  outputDir: "../artifacts/phase2/playwright",
  reporter: [
    ["list"],
    ["json", { outputFile: "../artifacts/phase2/browser-results.json" }],
  ],
});
