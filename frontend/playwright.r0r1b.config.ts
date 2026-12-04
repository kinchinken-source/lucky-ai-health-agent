import { defineConfig } from "@playwright/test";
import base from "./playwright.phase5a.config";
const output = process.env.LUCKY_ARTIFACT_DIR || "../artifacts/r0r1b";
export default defineConfig({
  ...base,
  testMatch: [...(base.testMatch as string[]), "harness.spec.ts"],
  outputDir: `${output}/playwright`,
  reporter: [["list"], ["json", { outputFile: `${output}/browser-results.json` }]],
});
