import { defineConfig } from "@playwright/test";

const root = process.env.LUCKY_VALLEY_INSTANCE;
const address = process.env.LUCKY_VALLEY_URL;
const artifacts = process.env.LUCKY_VALLEY_ARTIFACTS;
if (!root?.startsWith("/tmp/lucky27-protected-qa-") || !address ||
    !/^http:\/\/127\.0\.0\.1:\d+$/.test(address) || !artifacts) {
  throw new Error("A dedicated loopback synthetic Lucky instance and artifact directory are required.");
}

export default defineConfig({
  testDir: "./e2e",
  testMatch: "lucky-valley.spec.ts",
  workers: 1,
  retries: 0,
  timeout: 180_000,
  outputDir: artifacts + "/playwright",
  reporter: [["list"], ["json", { outputFile: artifacts + "/results.json" }]],
  use: {
    baseURL: address,
    viewport: { width: 1440, height: 1010 },
    launchOptions: { executablePath: process.env.LUCKY_BROWSER_EXECUTABLE },
  },
});
