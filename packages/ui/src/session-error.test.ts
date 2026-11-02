import { describe, expect, it } from "vitest";
import { sessionError } from "../../../apps/vtex-admin/react/session-error";

describe("Admin session error diagnostics", () => {
  it("identifies the rejected step without rendering an upstream body", () => {
    const message = sessionError(403, {
      code: "SESSION_ORIGIN_REJECTED", error: "secret upstream body", token: "secret-token",
    });
    expect(message).toContain("HTTP 403");
    expect(message).toContain("SESSION_ORIGIN_REJECTED");
    expect(message).not.toContain("secret");
  });
  it("handles gateway HTML or missing JSON safely", () => {
    expect(sessionError(403, null)).toContain("HTTP 403");
    expect(sessionError(502, "<html>secret</html>")).not.toContain("secret");
  });
  it("rejects arbitrary diagnostic text", () => {
    expect(sessionError(403, {code:"invalid: secret-token"})).not.toContain("secret");
  });
});
