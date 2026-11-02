import { afterEach, expect, it, vi } from "vitest";
import { LOCAL_BACKEND_URL, resolveBackendUrl } from "./config";
const remote = "https://public-backend.test";
afterEach(() => vi.unstubAllGlobals());

it("prefers local readiness and never sends credentials during discovery", async () => {
  const fetcher = vi.fn<typeof fetch>(
    async () => new Response(JSON.stringify({ status: "ready" })),
  );
  vi.stubGlobal("fetch", fetcher);
  expect(await resolveBackendUrl(remote)).toBe(LOCAL_BACKEND_URL);
  expect(fetcher.mock.calls[0][0]).toBe(LOCAL_BACKEND_URL + "/ready");
  expect(fetcher.mock.calls[0][1]).toMatchObject({
    credentials: "omit",
    redirect: "error",
  });
});
it.each([503, 404])(
  "uses public URL when local readiness returns %s",
  async (status) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status })),
    );
    expect(await resolveBackendUrl(remote)).toBe(remote);
  },
);
it("does not trust an unrelated local service on port 8000", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ status: "ok" }))),
  );
  expect(await resolveBackendUrl(remote)).toBe(remote);
});
it("uses public URL on local connection failures/timeouts", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => {
      throw new TypeError("network");
    }),
  );
  expect(await resolveBackendUrl(remote)).toBe(remote);
});
it("keeps local-only builds working without a public URL", async () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  expect(await resolveBackendUrl("")).toBe(LOCAL_BACKEND_URL);
  expect(fetcher).not.toHaveBeenCalled();
});
