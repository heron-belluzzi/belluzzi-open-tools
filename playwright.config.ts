import { defineConfig, devices } from "@playwright/test";

const packaged = process.env.TOOLS_PACKAGED === "1";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: packaged ? "http://127.0.0.1:13020" : "http://127.0.0.1:3000",
    trace: "on-first-retry",
    launchOptions: {
      args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"],
    },
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: packaged ? undefined : {
    command: process.env.TOOLS_EDGE ? "edge/target/release/tools-edge" : process.env.CI
      ? "npm run start"
      : "npm run build && npm run start",
    url: "http://127.0.0.1:3000/api/health",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
