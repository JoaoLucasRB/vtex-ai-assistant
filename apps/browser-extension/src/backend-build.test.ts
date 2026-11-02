import { afterEach, expect, it, vi } from "vitest";
import { backendConfig } from "../scripts/backend-config.mjs";
afterEach(() => vi.unstubAllEnvs());
it("uses PUBLIC_URL as the public fallback without embedding private configuration", () => {
  vi.stubEnv("VTEX_BACKEND_URL", "");
  vi.stubEnv("VITE_BACKEND_URL", "");
  vi.stubEnv("PUBLIC_URL", "https://public-backend.test");
  vi.stubEnv("GROQ_API_KEY", "synthetic-secret");
  expect(backendConfig()).toEqual({
    local: "http://localhost:8000",
    remote: "https://public-backend.test",
  });
  expect(JSON.stringify(backendConfig())).not.toContain("synthetic-secret");
});
it("allows an explicit public override and trims copied whitespace", () => {
  vi.stubEnv("VTEX_BACKEND_URL", "https://override.test\u00a0");
  expect(backendConfig().remote).toBe("https://override.test");
});
it.each([
  "http://remote.test",
  "https://user:secret@remote.test",
  "https://remote.test/path",
  "https://remote.test?token=secret",
])("rejects unsafe backend configuration: %s", (value) => {
  vi.stubEnv("VTEX_BACKEND_URL", value);
  expect(() => backendConfig()).toThrow();
});
