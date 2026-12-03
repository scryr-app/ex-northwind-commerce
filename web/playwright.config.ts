import { defineConfig } from "@playwright/test";

const baseURL = "http://127.0.0.1:4173";

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results/playwright/artifacts",
  reporter: [["list"], ["junit", { outputFile: "test-results/playwright/junit.xml" }]],
  use: { baseURL },
  projects: [{ name: "Chromium", use: { browserName: "chromium" } }],
  webServer: {
    command: "npm run dev -- --host 127.0.0.1 --port 4173 --strictPort",
    env: { VITE_API_URL: baseURL + "/api" },
    url: baseURL,
  },
});
