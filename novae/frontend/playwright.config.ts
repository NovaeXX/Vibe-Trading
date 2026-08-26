import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  outputDir: "node_modules/.cache/playwright-results",
  reporter: "line",
  timeout: 30_000,
  use: {
    baseURL: "http://127.0.0.1:43176",
    browserName: "chromium",
    headless: true,
    launchOptions: {
      executablePath: process.env.CHROME_PATH ?? "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    },
    viewport: { width: 390, height: 844 },
    hasTouch: true,
  },
  webServer: {
    command: "node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 43176",
    url: "http://127.0.0.1:43176",
    reuseExistingServer: false,
  },
});
