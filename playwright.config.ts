import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "tests/e2e",
  use: { baseURL: "http://127.0.0.1:5173", headless: true },
  webServer: {
    command:
      "pnpm --filter @catalog/extension dev --host 127.0.0.1 --port 5173 --strictPort",
    url: "http://127.0.0.1:5173/tests/demo.html",
    reuseExistingServer: !process.env.CI,
  },
  reporter: "list",
});
