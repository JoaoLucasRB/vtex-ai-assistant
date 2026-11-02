import { beforeEach, describe, expect, it, vi } from "vitest";
let data: Record<string, any>, saved: Record<string, any>;
let listener: (message: any, sender: any, reply: (r: any) => void) => boolean;
let removed: (id: number) => void, updated: (id: number, change: any) => void;
let cookieChanged: (change: any) => void;
const sender = { url: "chrome-extension://test/panel.html" };
const session = (account: string, expired = false) => ({
  account,
  userId: "user",
  accessToken: "app-" + account,
  refreshToken: "refresh-" + account,
  expiresAt: new Date(Date.now() + (expired ? -1000 : 60000)).toISOString(),
  capabilities: ["read"],
});
function pending(account = "hibrido") {
  return {
    flow: "cookie",
    code: "c".repeat(43),
    verifier: "v".repeat(43),
    account,
    tabId: 42,
    storeId: "0",
    expires: Date.now() + 600000,
  };
}
function cookie() {
  return {
    name: "VtexIdclientAutCookie",
    value: "vtex-secret-never-persist",
    domain: "hibrido.myvtex.com",
    storeId: "0",
    httpOnly: true,
    secure: true,
  };
}
async function send(message: any, origin: any = sender) {
  return new Promise<any>((resolve) =>
    listener({ userId: "user", ...message }, origin, resolve),
  );
}
const settle = () => new Promise((r) => setTimeout(r, 10));
beforeEach(async () => {
  vi.resetModules();
  data = {
    connections: {
      hibrido: { url: "https://backend.test", session: session("hibrido") },
      other: { url: "https://backend.test", session: session("other") },
    },
    selected: "hibrido",
  };
  saved = {};
  const store = (target: Record<string, any>) => ({
    get: vi.fn(async () => structuredClone(target)),
    set: vi.fn(async (v) => {
      Object.assign(target, structuredClone(v));
    }),
    remove: vi.fn(async (key) => {
      delete target[key];
    }),
    setAccessLevel: vi.fn(async () => {}),
  });
  vi.stubGlobal("chrome", {
    storage: { session: store(data), local: store(saved) },
    extension: { inIncognitoContext: false },
    permissions: {
      contains: vi.fn(async () => true),
      remove: vi.fn(async () => true),
      onAdded: { addListener: vi.fn() },
    },
    cookies: {
      get: vi.fn(async () => null),
      getAllCookieStores: vi.fn(async () => [{ id: "0", tabIds: [42] }]),
      onChanged: {
        addListener: (fn: any) => {
          cookieChanged = fn;
        },
      },
    },
    sidePanel: {
      setPanelBehavior: vi.fn(async () => {}),
      open: vi.fn(async () => {}),
    },
    runtime: {
      getURL: (p: string) => "chrome-extension://test/" + p,
      onMessage: {
        addListener: (fn: any) => {
          listener = fn;
        },
      },
    },
    tabs: {
      onRemoved: {
        addListener: (fn: any) => {
          removed = fn;
        },
      },
      onUpdated: {
        addListener: (fn: any) => {
          updated = fn;
        },
      },
      create: vi.fn(async () => ({ id: 42 })),
      get: vi.fn(async () => ({
        id: 42,
        url: "https://hibrido.myvtex.com/admin",
        incognito: false,
      })),
      query: vi.fn(async () => [
        {
          id: 1,
          url: "https://other.myvtex.com/admin/catalog/products/product/123",
        },
      ]),
    },
    scripting: {
      executeScript: vi.fn(async () => [{ result: { title: "Test" } }]),
      getRegisteredContentScripts: vi.fn(async () => []),
      registerContentScripts: vi.fn(async () => {}),
      unregisterContentScripts: vi.fn(async () => {}),
    },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input) =>
      String(input).endsWith("/ready")
        ? new Response(JSON.stringify({ status: "ready" }))
        : String(input).endsWith("/cookie/start")
          ? new Response(
              JSON.stringify({ code: "c".repeat(43), expiresIn: 600 }),
            )
          : new Response(
              JSON.stringify({
                account: "other",
                userId: "user",
                data: { conversations: [] },
              }),
            ),
    ),
  );
  await import("./background");
  await settle();
});
describe("cookie login and account boundaries", () => {
  it("pins public login completion and cancellation to the selected backend", async () => {
    data.pending = { ...pending(), backendUrl: "https://remote-backend.test" };
    vi.mocked(chrome.cookies.get).mockResolvedValue(cookie() as any);
    vi.mocked(fetch).mockImplementation(
      async () => new Response(JSON.stringify(session("hibrido"))),
    );
    const result = await send({ type: "exchange" });
    expect(result.error).toBeUndefined();
    expect(data.connections.hibrido.url).toBe("https://remote-backend.test");
    expect(vi.mocked(fetch).mock.calls[0][0]).toBe(
      "https://remote-backend.test/auth/extension/cookie/complete",
    );
    expect(
      vi
        .mocked(fetch)
        .mock.calls.some((call) => String(call[0]).endsWith("/ready")),
    ).toBe(false);
    data.pending = { ...pending(), backendUrl: "https://remote-backend.test" };
    await send({ type: "cancel" });
    expect(vi.mocked(fetch).mock.calls.slice(-1)[0]?.[0]).toBe(
      "https://remote-backend.test/auth/extension/cancel",
    );
  });
  it("updates a legacy read-only connection with server-verified standard capabilities", async () => {
    vi.mocked(fetch).mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            account: "hibrido",
            userId: "user",
            capabilities: ["read", "audit", "review"],
          }),
        ),
    );
    const result = await send({ type: "select", account: "hibrido" });
    expect(result.data.capabilities).toEqual(["read", "audit", "review"]);
    expect(data.connections.hibrido.session.capabilities).toEqual([
      "read",
      "audit",
      "review",
    ]);
    expect(data.connections.other.session.capabilities).toEqual(["read"]);
    expect(JSON.stringify(result)).not.toContain("accessToken");
    expect(chrome.cookies.get).not.toHaveBeenCalled();
  });
  it("coalesces refresh for concurrent requests without consulting VTEX cookies", async () => {
    data.connections.hibrido.session = session("hibrido", true);
    vi.mocked(fetch).mockImplementation(async (input) =>
      String(input).endsWith("/auth/refresh")
        ? new Response(JSON.stringify(session("hibrido")))
        : new Response(JSON.stringify({ data: { conversations: [] } })),
    );
    await Promise.all([
      send({ type: "graphql", account: "hibrido", query: "{conversations}" }),
      send({ type: "graphql", account: "hibrido", query: "{conversations}" }),
    ]);
    expect(
      vi
        .mocked(fetch)
        .mock.calls.filter((c) => String(c[0]).endsWith("/auth/refresh")),
    ).toHaveLength(1);
    expect(chrome.cookies.get).not.toHaveBeenCalled();
  });
  it("opens plain account Admin, uses a fixed backend and prevents duplicate attempts", async () => {
    expect(
      (
        await send({
          type: "connect",
          account: "hibrido",
          url: "https://untrusted.test",
        })
      ).error,
    ).toBeUndefined();
    expect(chrome.tabs.create).toHaveBeenCalledWith({
      url: "https://hibrido.myvtex.com/admin",
    });
    expect(
      vi
        .mocked(fetch)
        .mock.calls.find((c) => String(c[0]).endsWith("/cookie/start"))?.[0],
    ).toBe("http://localhost:8000/auth/extension/cookie/start");
    expect(data.pending.flow).toBe("cookie");
    expect(data.pending.backendUrl).toBe("http://localhost:8000");
    expect(data.pending.handoff).toBeUndefined();
    expect((await send({ type: "connect", account: "other" })).error).toContain(
      "andamento",
    );
  });
  it("waits without a cookie and queries only the account URL and bound store", async () => {
    data.pending = pending();
    await send({ type: "exchange" });
    expect(chrome.cookies.get).toHaveBeenCalledWith({
      name: "VtexIdclientAutCookie",
      url: "https://hibrido.myvtex.com/admin",
      storeId: "0",
    });
    expect(fetch).not.toHaveBeenCalled();
    expect(data.pending).toBeDefined();
  });
  it("completes with a cookie without exposing the VTEX token to storage or replies", async () => {
    data.pending = pending();
    vi.mocked(chrome.cookies.get).mockResolvedValue(cookie() as any);
    vi.mocked(fetch).mockResolvedValue(
      new Response(JSON.stringify(session("hibrido"))),
    );
    const result = await send({ type: "exchange" });
    expect(result.data.notice).toBe("Conta reconectada");
    expect(data.pending).toBeUndefined();
    expect(JSON.stringify({ data, saved, result })).not.toContain(
      cookie().value,
    );
    const body = JSON.parse(String(vi.mocked(fetch).mock.calls[0][1]?.body));
    expect(body.token).toBe(cookie().value);
    expect(chrome.scripting.registerContentScripts).toHaveBeenCalled();
  });
  it("does not follow cookie logout after an application connection is established", async () => {
    cookieChanged({ removed: true, cookie: cookie() });
    await settle();
    expect(data.connections.hibrido).toBeDefined();
    expect(fetch).not.toHaveBeenCalled();
  });
  it("resumes an existing pending attempt after service-worker restart", async () => {
    data.pending = pending();
    vi.mocked(chrome.cookies.get).mockResolvedValue(cookie() as any);
    vi.mocked(fetch).mockResolvedValue(
      new Response(JSON.stringify(session("hibrido"))),
    );
    vi.resetModules();
    await import("./background");
    await settle();
    expect(data.pending).toBeUndefined();
    expect(data.connections.hibrido.session.account).toBe("hibrido");
  });
  it("reacts to a new cookie and to navigation in the bound tab", async () => {
    data.pending = pending();
    cookieChanged({
      removed: false,
      cookie: { ...cookie(), domain: "unrelated.test" },
    });
    await settle();
    expect(chrome.cookies.get).not.toHaveBeenCalled();
    updated(99, { status: "complete" });
    await settle();
    expect(chrome.cookies.get).not.toHaveBeenCalled();
    updated(42, { status: "complete" });
    await settle();
    expect(chrome.cookies.get).toHaveBeenCalledTimes(1);
    cookieChanged({ removed: false, cookie: cookie() });
    await settle();
    expect(chrome.cookies.get).toHaveBeenCalledTimes(2);
  });
  it.each(["domain", "store", "incognito", "permission"])(
    "rejects invalid %s context",
    async (mode) => {
      data.pending = pending();
      if (mode === "domain")
        vi.mocked(chrome.cookies.get).mockResolvedValue({
          ...cookie(),
          domain: "wrong.test",
        } as any);
      if (mode === "store")
        vi.mocked(chrome.cookies.getAllCookieStores).mockImplementation(
          async () => [{ id: "1", tabIds: [42] }],
        );
      if (mode === "incognito")
        vi.mocked(chrome.tabs.get).mockResolvedValue({
          id: 42,
          url: "https://hibrido.myvtex.com/admin",
          incognito: true,
        } as any);
      if (mode === "permission")
        vi.mocked(chrome.permissions.contains).mockImplementation(
          async () => false,
        );
      expect((await send({ type: "exchange" })).error).toBeDefined();
      expect(
        vi
          .mocked(fetch)
          .mock.calls.every((c) => !String(c[0]).endsWith("/cookie/complete")),
      ).toBe(true);
    },
  );
  it("does not read cookies when the login tab navigates to another origin", async () => {
    data.pending = pending();
    vi.mocked(chrome.tabs.get).mockResolvedValue({
      id: 42,
      url: "https://other.myvtex.com/admin",
    } as any);
    await send({ type: "exchange" });
    expect(chrome.cookies.get).not.toHaveBeenCalled();
  });
  it("keeps waiting for invalid cookies but never bypasses a permissions denial", async () => {
    data.pending = pending();
    vi.mocked(chrome.cookies.get).mockResolvedValue(cookie() as any);
    vi.mocked(fetch).mockResolvedValue(new Response("{}", { status: 401 }));
    expect((await send({ type: "exchange" })).error).toBeUndefined();
    expect(data.pending).toBeDefined();
    vi.mocked(fetch).mockImplementation(
      async (input) =>
        new Response("{}", {
          status: String(input).endsWith("/cancel") ? 200 : 403,
        }),
    );
    expect((await send({ type: "exchange" })).error).toContain("permissões");
    expect(data.pending).toBeUndefined();
  });
  it("expires attempts and cancels when the bound tab closes", async () => {
    data.pending = { ...pending(), expires: Date.now() - 1 };
    expect((await send({ type: "exchange" })).error).toContain("expirada");
    expect(data.pending).toBeUndefined();
    data.pending = pending();
    removed(42);
    await settle();
    expect(data.pending).toBeUndefined();
  });
  it("rejects late login responses after cancellation and revokes the issued session", async () => {
    data.pending = pending();
    vi.mocked(chrome.cookies.get).mockResolvedValue(cookie() as any);
    let resolve!: (r: Response) => void;
    vi.mocked(fetch).mockImplementation(async (input) =>
      String(input).endsWith("/cookie/complete")
        ? new Promise((r) => {
            resolve = r;
          })
        : new Response("{}"),
    );
    const task = send({ type: "exchange" });
    await settle();
    await send({ type: "cancel" });
    resolve(new Response(JSON.stringify(session("hibrido"))));
    expect((await task).error).toContain("cancelada");
    expect(data.pending).toBeUndefined();
    expect(
      vi.mocked(fetch).mock.calls.some((c) => String(c[0]).endsWith("/logout")),
    ).toBe(true);
  });
  it("denies content scripts access to login, handoff and GraphQL", async () => {
    for (const type of [
      "connect",
      "exchange",
      "handoff",
      "graphql",
      "delete-account",
    ]) {
      const r = await send(
        { type, account: "hibrido" },
        { url: "https://hibrido.myvtex.com/admin", tab: { id: 42 } },
      );
      expect(r.error).toContain("Origem");
    }
    expect(chrome.cookies.get).not.toHaveBeenCalled();
  });
  it("migrates old pending handoffs without removing existing connections", async () => {
    data.pending = { code: "old", verifier: "old", handoff: "old" };
    const r = await send({ type: "state" });
    expect(r.data.pending).toBeNull();
    expect(data.connections.hibrido).toBeDefined();
    expect(JSON.stringify(r)).not.toContain("handoff");
  });
  it("keeps saved account names after logout and browser session loss", async () => {
    await send({ type: "state" });
    data.connections = {};
    expect((await send({ type: "state" })).data.accounts).toEqual([
      { account: "hibrido", connected: false, userId: undefined },
      { account: "other", connected: false, userId: undefined },
    ]);
  });
  it("does not mix account state and refuses stale GraphQL calls", async () => {
    await send({ type: "select", account: "other" });
    expect(
      (await send({ type: "graphql", account: "hibrido", query: "{session}" }))
        .error,
    ).toContain("Conta ativa mudou");
    expect(
      (await send({ type: "page-context", account: "other" })).data.account,
    ).toBe("other");
  });
  it("deletes the saved connection and unregisters only its widget and host permission", async () => {
    expect(
      (await send({ type: "delete-account", account: "hibrido" })).error,
    ).toBeUndefined();
    expect(data.connections.hibrido).toBeUndefined();
    expect(data.connections.other).toBeDefined();
    expect(chrome.permissions.remove).toHaveBeenCalledWith({
      origins: ["https://hibrido.myvtex.com/*"],
    });
    expect(chrome.scripting.unregisterContentScripts).toHaveBeenCalledWith({
      ids: ["catalog-account-hibrido"],
    });
  });
  it("retains connections on backend network failure and refuses selection", async () => {
    vi.mocked(fetch).mockRejectedValue(new TypeError("network"));
    expect(
      (await send({ type: "state", refresh: true })).data.warning,
    ).toContain("indisponível");
    expect((await send({ type: "select", account: "other" })).error).toContain(
      "indisponível",
    );
    expect(data.connections.hibrido).toBeDefined();
  });
});

describe("same-account identity replacement", () => {
  it("rejects stale user operations before contacting the backend", async () => {
    data.connections.hibrido.session.userId = "replacement-user";
    const calls = vi.mocked(fetch).mock.calls.length;
    for (const type of [
      "graphql",
      "logout",
      "delete-account",
      "page-context",
      "select",
    ]) {
      const result = await send({
        type,
        account: "hibrido",
        userId: "old-user",
        query: "{conversations}",
      });
      expect(result.error).toContain("Identidade ativa mudou");
    }
    expect(vi.mocked(fetch).mock.calls.length).toBe(calls);
  });
  it("discards a GraphQL response when the account changes users in flight", async () => {
    let resolve!: (value: Response) => void;
    vi.mocked(fetch).mockImplementation(
      () =>
        new Promise((r) => {
          resolve = r;
        }),
    );
    const pending = send({
      type: "graphql",
      account: "hibrido",
      userId: "user",
      query: "{conversations}",
    });
    await vi.waitFor(() => expect(resolve).toBeDefined());
    data.connections.hibrido.session = session("hibrido");
    data.connections.hibrido.session.userId = "new-user";
    resolve(
      new Response(
        JSON.stringify({
          data: { conversations: [{ message: "old-private-message" }] },
        }),
      ),
    );
    const result = await pending;
    expect(result.error).toContain("Identidade ativa mudou");
    expect(JSON.stringify(result)).not.toContain("old-private-message");
  });
});
