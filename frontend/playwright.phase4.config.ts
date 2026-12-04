import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  testMatch: ["phase4.spec.ts", "phase3*.spec.ts", "phase2.spec.ts"],
  timeout: 60000,
  retries: 0,
  workers: 1,
  use: {
    baseURL: process.env.LUCKY_TEST_URL || "http://127.0.0.1:5176",
    headless: true,
    launchOptions: {
      executablePath: process.env.LUCKY_BROWSER_EXECUTABLE || undefined,
    },
    screenshot: "only-on-failure",
  },
  outputDir: "../artifacts/phase4/playwright",
  reporter: [
    ["list"],
    ["json", { outputFile: "../artifacts/phase4/browser-results.json" }],
  ],
});
