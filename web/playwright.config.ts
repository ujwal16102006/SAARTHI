import fs from "fs";
import { defineConfig } from "@playwright/test";

const winChrome = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const hasWinChrome = process.platform === "win32" && fs.existsSync(winChrome);

export default defineConfig({
  testDir: "./src/__tests__/e2e",
  timeout: 45000,
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3000",
    headless: true,
    ...(hasWinChrome ? { launchOptions: { executablePath: winChrome } } : {}),
  },
});
