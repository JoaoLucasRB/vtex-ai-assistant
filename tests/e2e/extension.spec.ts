import { test, expect, chromium } from "@playwright/test";
import { mkdtemp, rm, cp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";

async function launch() {
  const root = await mkdtemp(path.join(tmpdir(), "catalog-cookie-extension-"));
  const extension = path.join(root, "extension");
  await cp(path.resolve("apps/browser-extension/dist"), extension, {
    recursive: true,
  });
  const manifestPath = path.join(extension, "manifest.json");
  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
  // Pregrant only synthetic fixture hosts; browser permission denial is covered in component/unit tests.
  manifest.permissions.push("cookies");
  delete manifest.optional_permissions;
  manifest.host_permissions.push(
    "https://hibrido.myvtex.com/*",
    "https://other.myvtex.com/*",
  );
  await writeFile(manifestPath, JSON.stringify(manifest));
  const context = await chromium.launchPersistentContext(
    path.join(root, "profile"),
    {
      headless: true,
      channel: "chromium",
      args: [
        "--disable-extensions-except=" + extension,
        "--load-extension=" + extension,
      ],
    },
  );
  const worker =
    context.serviceWorkers()[0] ||
    (await context.waitForEvent("serviceworker"));
  const id = new URL(worker.url()).host;
  await context.route(
    /^https:\/\/(hibrido|other)\.myvtex\.com\/admin(?:[/?].*)?$/,
    (route) =>
      route.fulfill({
        contentType: "text/html; charset=utf-8",
        body: '<html lang="pt-BR"><head><meta charset="utf-8"></head><body><h1>VTEX Admin simulado</h1><button>Entrar na VTEX</button></body></html>',
      }),
  );
  await worker.evaluate(() => {
    const w = globalThis as any;
    w.loginAttempts = {};
    w.cookieCompletions = 0;
    w.auditJobs = {};
    w.auditReviews = {};
    w.outcomeMessages = {};
    w.fetch = async (input: string, init: RequestInit = {}) => {
      const url = String(input),
        body = JSON.parse(String(init.body || "{}"));
      if (url.endsWith("/ready"))
        return new Response(JSON.stringify({ status: "ready" }));
      if (url.endsWith("/cookie/start")) {
        const code = crypto.randomUUID();
        w.loginAttempts[code] = body.account;
        return new Response(JSON.stringify({ code, expiresIn: 600 }));
      }
      if (url.endsWith("/cookie/complete")) {
        const account = w.loginAttempts[body.code];
        if (body.token !== "synthetic-vtex-cookie-" + account)
          return new Response("{}", { status: 401 });
        w.cookieCompletions++;
        return new Response(
          JSON.stringify({
            account,
            userId: "synthetic-user",
            accessToken: "app-" + account,
            refreshToken: "refresh-" + account,
            expiresAt: new Date(Date.now() + 600000).toISOString(),
            capabilities: ["read", "audit", "review"],
          }),
        );
      }
      if (url.endsWith("/auth/session"))
        return new Response(
          JSON.stringify({
            capabilities: ["read", "audit", "review"],
            userId: "synthetic-user",
            account: String((init.headers as any).Authorization).replace(
              "Bearer app-",
              "",
            ),
          }),
        );
      if (url.endsWith("/graphql")) {
        const account = String((init.headers as any).Authorization).replace(
          "Bearer app-",
          "",
        );
        const query = body.query || "",
          variables = body.variables || {};
        if (query.includes("mutation Chat")) {
          w.auditJobs[account] = {
            id: "audit-" + account,
            account,
            kind: "catalog",
            state: "completed",
            productIds: ["123"],
            productCount: 1,
            createdAt: new Date().toISOString(),
            cancelRequested: false,
            results: {
              progress: 1,
              errors: [],
              products: {
                "123": {
                  snapshot: { name: "Suco 500 ml" },
                  partial: false,
                  coverage: [],
                  findings: [
                    {
                      id: "finding",
                      product_id: "123",
                      field: "description",
                      rule: "consistency.volume",
                      nature: "possivel_inconsistencia",
                      severity: "alta",
                      problem: "Volume divergente",
                      evidence: [
                        { field: "description", value: "Embalagem de 300 ml" },
                      ],
                      action: "confirmar",
                    },
                  ],
                },
              },
            },
          };
          const at = new Date().toISOString();
          const sent = {
            id: "chat-" + account,
            message: variables.message,
            answer: "Auditoria iniciada: audit-" + account,
            at,
          };
          w.outcomeMessages[account] = [
            {
              id: "outcome-" + account,
              message: "",
              answer: "Auditoria audit-" + account + ": concluída.",
              at: new Date(Date.now() + 100).toISOString(),
            },
            sent,
          ];
          return new Response(
            JSON.stringify({
              data: {
                sendMessage: sent,
              },
            }),
          );
        }
        if (query.includes("AuditHistory")) {
          const job = w.auditJobs[account];
          return new Response(
            JSON.stringify({
              data: {
                audits: {
                  nodes: job
                    ? [
                        {
                          id: job.id,
                          account,
                          kind: "catalog",
                          state: job.state,
                          createdAt: job.createdAt,
                          productCount: job.productCount,
                          progress: 1,
                        },
                      ]
                    : [],
                  endCursor: null,
                  hasNextPage: false,
                },
              },
            }),
          );
        }
        if (query.includes("query Audit("))
          return new Response(
            JSON.stringify({ data: { audit: w.auditJobs[account] } }),
          );
        if (query.includes("query Reviews"))
          return new Response(
            JSON.stringify({
              data: { reviews: w.auditReviews[account] || [] },
            }),
          );
        if (query.includes("mutation Review")) {
          w.auditReviews[account] = [
            {
              findingId: variables.finding,
              decision: variables.decision,
              adjusted: variables.adjusted,
            },
          ];
          return new Response(
            JSON.stringify({ data: { review: w.auditReviews[account][0] } }),
          );
        }
        if (query.includes("exportAudit"))
          return new Response(
            JSON.stringify({
              data: {
                exportAudit:
                  variables.format === "csv"
                    ? "produto,campo\n123,description"
                    : "[]",
              },
            }),
          );
        return new Response(
          JSON.stringify({
            data: {
              conversations: w.outcomeMessages[account] || [
                {
                  id: "initial-" + account,
                  message: "histórico " + account,
                  answer: "Resposta " + account,
                },
              ],
            },
          }),
        );
      }
      return new Response("{}");
    };
  });
  const cookie = async (account: string) =>
    context.addCookies([
      {
        name: "VtexIdclientAutCookie",
        value: "synthetic-vtex-cookie-" + account,
        domain: account + ".myvtex.com",
        path: "/",
        httpOnly: true,
        secure: true,
        sameSite: "Lax",
      },
    ]);
  return {
    context,
    worker,
    id,
    cookie,
    close: async () => {
      await context.close();
      await rm(root, { recursive: true, force: true });
    },
  };
}

test("Smollan empty, saved and pending layouts fit a narrow side panel", async () => {
  const app = await launch();
  try {
    const panel = await app.context.newPage();
    await panel.setViewportSize({ width: 320, height: 600 });
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    await expect(panel.getByText("Nenhuma conta salva.")).toBeVisible();
    const logo = panel.getByAltText("SMOLLAN");
    await expect(logo).toBeVisible();
    expect(
      await logo.evaluate((image: HTMLImageElement) => image.naturalWidth),
    ).toBeGreaterThan(0);
    await panel.screenshot({
      path: ".tools/smollan-empty.png",
      fullPage: true,
    });
    await panel.getByRole("button", { name: "Ajuda", exact: true }).click();
    await expect(
      panel.getByRole("button", { name: "Fechar ajuda" }),
    ).toBeFocused();
    await panel.keyboard.press("Escape");
    await expect(
      panel.getByRole("button", { name: "Ajuda", exact: true }),
    ).toBeFocused();
    await panel.getByRole("button", { name: "Adicionar conta" }).click();
    await panel.getByLabel("Conta", { exact: true }).fill("hibrido");
    const opened = app.context.waitForEvent("page");
    await panel.getByRole("button", { name: "Conectar pelo Admin" }).click();
    const admin = await opened;
    await admin.waitForLoadState();
    await admin.goto("https://hibrido.myvtex.com/admin");
    await expect(
      panel.getByText("Aguardando login no Admin de hibrido…"),
    ).toBeVisible();
    await expect(panel.getByText("Nenhuma conta salva.")).toHaveCount(0);
    await panel.screenshot({
      path: ".tools/smollan-pending.png",
      fullPage: true,
    });
    expect(
      await panel.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await app.cookie("hibrido");
    await expect(
      panel.getByRole("button", { name: "hibrido — Conectado" }),
    ).toBeVisible({ timeout: 15000 });
    await panel.screenshot({
      path: ".tools/smollan-saved.png",
      fullPage: true,
    });
    expect(
      await panel.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    const row = panel.getByRole("button", { name: "hibrido — Conectado" });
    const actions = panel.getByRole("button", {
      name: "Ações da conta hibrido",
    });
    expect(
      await row.evaluate((element) =>
        element.contains(document.querySelector(".cai-account-actions")),
      ),
    ).toBe(false);
    await expect(actions).toBeVisible();
    await actions.click();
    await expect(
      panel.getByRole("menuitem", { name: "Apagar conta" }),
    ).toBeFocused();
    await panel.keyboard.press("Escape");
    await expect(actions).toBeFocused();
  } finally {
    await app.close();
  }
});

test("extension shows saved accounts and clears agent content on switching", async () => {
  const app = await launch();
  try {
    await app.worker.evaluate(async () => {
      const make = (account: string) => ({
        url: "http://localhost:8000",
        session: {
          account,
          userId: "synthetic-user",
          accessToken: "app-" + account,
          refreshToken: "refresh-" + account,
          expiresAt: new Date(Date.now() + 600000).toISOString(),
          capabilities: ["read"],
        },
      });
      await chrome.storage.session.set({
        connections: { hibrido: make("hibrido"), other: make("other") },
      });
    });
    const panel = await app.context.newPage();
    await panel.setViewportSize({ width: 390, height: 850 });
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    await panel.getByRole("button", { name: "hibrido — Conectado" }).click();
    await expect(panel.getByRole("log")).toContainText("histórico hibrido");
    await panel.getByRole("button", { name: "Trocar Conta" }).click();
    await panel.getByRole("button", { name: "other — Conectado" }).click();
    await expect(panel.getByRole("log")).toContainText("histórico other");
    await expect(panel.getByRole("log")).not.toContainText("hibrido");
    await panel.getByRole("button", { name: "Apagar conta other" }).click();
    await expect(panel.getByText("Conta apagada")).toBeVisible();
    await expect(
      panel.getByRole("button", { name: "other — Conectado" }),
    ).toHaveCount(0);
    await panel.screenshot({
      path: ".tools/extension-accounts-preview.png",
      fullPage: true,
    });
  } finally {
    await app.close();
  }
});

test("HttpOnly cookies connect two accounts through plain Admin without the custom app", async () => {
  const app = await launch();
  try {
    let customAppRequests = 0;
    app.context.on("request", (r) => {
      if (
        r.url().includes("/admin/app/catalog-ai") ||
        r.url().includes("/_v/catalog-ai/")
      )
        customAppRequests++;
    });
    const panel = await app.context.newPage();
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    for (const account of ["hibrido", "other"]) {
      await panel.getByRole("button", { name: "Adicionar conta" }).click();
      await panel.getByLabel("Conta", { exact: true }).fill(account);
      const opened = app.context.waitForEvent("page");
      await panel.getByRole("button", { name: "Conectar pelo Admin" }).click();
      const admin = await opened;
      await admin.waitForLoadState();
      await admin.goto(`https://${account}.myvtex.com/admin`);
      expect(new URL(admin.url()).pathname).toBe("/admin");
      expect(new URL(admin.url()).search).toBe("");
      await admin.getByRole("button", { name: "Entrar na VTEX" }).click();
      await app.cookie(account);
      await expect(
        panel.getByRole("button", { name: `${account} — Conectado` }),
      ).toBeVisible();
      await expect(panel.getByText("Conta adicionada")).toBeVisible();
    }
    expect(customAppRequests).toBe(0);
    const state = await app.worker.evaluate(async () => ({
      session: await chrome.storage.session.get(null),
      local: await chrome.storage.local.get(null),
      completions: (globalThis as any).cookieCompletions,
    }));
    expect(JSON.stringify(state)).not.toContain("synthetic-vtex-cookie-");
    expect(state.completions).toBe(2);
    await app.context.clearCookies();
    await panel.getByRole("button", { name: "Atualizar lista" }).click();
    await expect(
      panel.getByRole("button", { name: "hibrido — Conectado" }),
    ).toBeVisible();
    await expect(
      panel.getByRole("button", { name: "other — Conectado" }),
    ).toBeVisible();
  } finally {
    await app.close();
  }
});

test("a pending login completes with the panel closed and resumes on reopen", async () => {
  const app = await launch();
  try {
    const panel = await app.context.newPage();
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    await panel.getByRole("button", { name: "Adicionar conta" }).click();
    await panel.getByLabel("Conta", { exact: true }).fill("hibrido");
    const opened = app.context.waitForEvent("page");
    await panel.getByRole("button", { name: "Conectar pelo Admin" }).click();
    const admin = await opened;
    await admin.waitForLoadState();
    await admin.goto("https://hibrido.myvtex.com/admin");
    await panel.close();
    await app.cookie("hibrido");
    await expect
      .poll(() =>
        app.worker.evaluate(
          async () =>
            !!((await chrome.storage.session.get("connections")) as any)
              .connections?.hibrido,
        ),
      )
      .toBe(true);
    const reopened = await app.context.newPage();
    await reopened.goto("chrome-extension://" + app.id + "/panel.html");
    await expect(reopened.getByText("Conta adicionada")).toBeVisible();
    await expect(
      reopened.getByRole("button", { name: "hibrido — Conectado" }),
    ).toBeVisible();
  } finally {
    await app.close();
  }
});

test("uses public backend without localhost and keeps that connection pinned when localhost returns", async () => {
  const manifest = JSON.parse(
    await readFile("apps/browser-extension/dist/manifest.json", "utf8"),
  );
  const remote = manifest.host_permissions
    .find((value: string) => value.startsWith("https://"))
    ?.replace(/\/\*$/, "");
  test.skip(!remote, "Build has no public fallback configured");
  const app = await launch();
  try {
    await app.worker.evaluate(() => {
      const w = globalThis as any;
      const original = w.fetch;
      w.backendRequests = [];
      w.localReady = false;
      w.fetch = async (input: string, init?: RequestInit) => {
        w.backendRequests.push(String(input));
        if (String(input) === "http://localhost:8000/ready")
          return new Response(
            JSON.stringify({ status: w.localReady ? "ready" : "not_ready" }),
            { status: w.localReady ? 200 : 503 },
          );
        return original(input, init);
      };
    });
    const panel = await app.context.newPage();
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    await panel.getByRole("button", { name: "Adicionar conta" }).click();
    await panel.getByLabel("Conta", { exact: true }).fill("hibrido");
    const opened = app.context.waitForEvent("page");
    await panel.getByRole("button", { name: "Conectar pelo Admin" }).click();
    const admin = await opened;
    await admin.goto("https://hibrido.myvtex.com/admin");
    await app.cookie("hibrido");
    await expect(
      panel.getByRole("button", { name: "hibrido — Conectado" }),
    ).toBeVisible();
    expect(
      await app.worker.evaluate(
        async () =>
          (await chrome.storage.session.get("connections")).connections.hibrido
            .url,
      ),
    ).toBe(remote);
    await app.worker.evaluate(() => {
      (globalThis as any).localReady = true;
    });
    await panel.getByRole("button", { name: "hibrido — Conectado" }).click();
    await expect(
      panel.getByRole("heading", { name: "Assistente de catálogo" }),
    ).toBeVisible();
    const requests = await app.worker.evaluate(
      () => (globalThis as any).backendRequests as string[],
    );
    expect(
      requests.some((url) => url === remote + "/auth/extension/cookie/start"),
    ).toBe(true);
    expect(
      requests.some(
        (url) => url === remote + "/auth/extension/cookie/complete",
      ),
    ).toBe(true);
    expect(
      requests
        .filter(
          (url) => url.includes("/graphql") || url.includes("/auth/session"),
        )
        .every((url) => url.startsWith(remote + "/")),
    ).toBe(true);
  } finally {
    await app.close();
  }
});

test("compact chat starts an audit, opens its history, reviews and exports details", async () => {
  const app = await launch();
  try {
    await app.worker.evaluate(async () => {
      await chrome.storage.session.set({
        connections: {
          hibrido: {
            url: "http://localhost:8000",
            session: {
              account: "hibrido",
              userId: "synthetic-user",
              accessToken: "app-hibrido",
              refreshToken: "refresh-hibrido",
              expiresAt: new Date(Date.now() + 600000).toISOString(),
              capabilities: ["read", "audit", "review"],
            },
          },
        },
      });
    });
    const panel = await app.context.newPage();
    await panel.setViewportSize({ width: 390, height: 1000 });
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    await panel.getByRole("button", { name: "hibrido — Conectado" }).click();
    const chat = panel.getByRole("region", {
      name: "Chat do catálogo",
      exact: true,
    });
    await expect(chat).toBeVisible();
    expect((await chat.boundingBox())!.height).toBe(400);
    await panel.getByLabel("Mensagem", { exact: true }).fill("/auditar 123");
    await panel.getByRole("button", { name: "Enviar", exact: true }).click();
    const row = panel.getByRole("button", {
      name: "Abrir auditoria audit-hibrido",
    });
    await expect(row).toBeVisible();
    await expect(row).toContainText("1 produto · Catálogo");
    await expect(panel.getByRole("log")).toContainText(
      "Auditoria audit-hibrido: concluída.",
    );
    await app.worker.evaluate(() => {
      (globalThis as any).outcomeMessages.hibrido.unshift({
        id: "failed-job-notice",
        message: "",
        answer: "Auditoria outra: falhou.",
        at: new Date(Date.now() + 200).toISOString(),
      });
    });
    await expect(panel.getByRole("log")).toContainText(
      "Auditoria outra: falhou.",
    );
    await expect(
      panel.getByText("Auditoria audit-hibrido: concluída.", { exact: true }),
    ).toHaveCount(1);
    expect((await chat.boundingBox())!.height).toBe(400);
    await panel.screenshot({
      path: ".tools/extension-audit-history.png",
      fullPage: true,
    });
    await row.scrollIntoViewIfNeeded();
    const scroll = await panel.evaluate(() => window.scrollY);
    await row.click();
    await expect(
      panel.getByRole("heading", { name: "Detalhes da auditoria" }),
    ).toBeVisible();
    await expect(panel.getByRole("log")).toHaveCount(0);
    await expect(
      panel.getByText("Embalagem de 300 ml", { exact: true }),
    ).toBeVisible();
    await panel.getByRole("button", { name: "Ajustar", exact: true }).click();
    await panel
      .getByLabel("Valor ajustado")
      .fill("Suco confirmado pelo revisor");
    await panel.getByRole("button", { name: "Salvar ajuste" }).click();
    await expect(panel.getByText(/Revisão registrada: Ajustado/)).toBeVisible();
    const download = panel.waitForEvent("download");
    await panel.getByRole("button", { name: "Exportar CSV" }).click();
    expect((await download).suggestedFilename()).toBe(
      "auditoria-audit-hibrido.csv",
    );
    await panel.screenshot({
      path: ".tools/extension-audit-details.png",
      fullPage: true,
    });
    await panel.getByRole("button", { name: "Voltar", exact: true }).click();
    await expect(
      panel.getByRole("heading", { name: "Histórico de auditorias" }),
    ).toBeVisible();
    await expect.poll(() => panel.evaluate(() => window.scrollY)).toBe(scroll);
    await expect(chat).toHaveCount(1);
  } finally {
    await app.close();
  }
});

test("new account connects via plain Admin then audits without an installed custom app", async () => {
  const app = await launch();
  try {
    let customRequests = 0;
    app.context.on("request", (request) => {
      if (/\/admin\/app\/catalog-ai|\/_v\/catalog-ai\//.test(request.url()))
        customRequests++;
    });
    const panel = await app.context.newPage();
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    await expect(panel.getByText("Nenhuma conta salva.")).toBeVisible();
    await panel.getByRole("button", { name: "Adicionar conta" }).click();
    await panel.getByLabel("Conta", { exact: true }).fill("other");
    const opened = app.context.waitForEvent("page");
    await panel.getByRole("button", { name: "Conectar pelo Admin" }).click();
    const admin = await opened;
    await admin.waitForLoadState();
    await admin.goto("https://other.myvtex.com/admin");
    await app.cookie("other");
    await panel.getByRole("button", { name: "other — Conectado" }).click();
    await panel.getByLabel("Mensagem", { exact: true }).fill("/auditar 123");
    await panel.getByRole("button", { name: "Enviar", exact: true }).click();
    await panel
      .getByRole("button", { name: "Abrir auditoria audit-other" })
      .click();
    await panel.getByRole("button", { name: "Aprovar", exact: true }).click();
    await expect(panel.getByText(/Revisão registrada: Aprovado/)).toBeVisible();
    const download = panel.waitForEvent("download");
    await panel.getByRole("button", { name: "Exportar CSV" }).click();
    expect((await download).suggestedFilename()).toBe(
      "auditoria-audit-other.csv",
    );
    expect(customRequests).toBe(0);
  } finally {
    await app.close();
  }
});

test("same-account users have separate chat, audits and notifications after identity replacement", async () => {
  const app = await launch();
  try {
    await app.worker.evaluate(async () => {
      const w = globalThis as any;
      const original = w.fetch;
      w.fetch = async (input: string, init: RequestInit = {}) => {
        const token = String((init.headers as any)?.Authorization || "");
        if (String(input).endsWith("/auth/session"))
          return new Response(
            JSON.stringify({
              account: "hibrido",
              userId: token.endsWith("alice") ? "alice" : "bob",
              capabilities: ["read", "audit", "review"],
            }),
          );
        const response = await original(input, init);
        if (!String(input).endsWith("/graphql")) return response;
        const body = await response.json();
        const normalize = (value: any): any =>
          Array.isArray(value)
            ? value.map(normalize)
            : value && typeof value === "object"
              ? Object.fromEntries(
                  Object.entries(value).map(([key, v]) => [
                    key,
                    key === "account" ? "hibrido" : normalize(v),
                  ]),
                )
              : value;
        return new Response(JSON.stringify(normalize(body)));
      };
    });
    const identity = async (user: string) =>
      app.worker.evaluate(async (user) => {
        await chrome.storage.session.set({
          connections: {
            hibrido: {
              url: "http://localhost:8000",
              session: {
                account: "hibrido",
                userId: user,
                accessToken: "app-hibrido-" + user,
                refreshToken: "refresh-" + user,
                expiresAt: new Date(Date.now() + 600000).toISOString(),
                capabilities: ["read", "audit", "review"],
              },
            },
          },
        });
      }, user);
    await identity("alice");
    const panel = await app.context.newPage();
    await panel.setViewportSize({ width: 390, height: 850 });
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    await panel.getByRole("button", { name: "hibrido — Conectado" }).click();
    await panel.getByLabel("Mensagem", { exact: true }).fill("/auditar 123");
    await panel.getByRole("button", { name: "Enviar", exact: true }).click();
    await expect(
      panel.getByRole("button", {
        name: "Abrir auditoria audit-hibrido-alice",
      }),
    ).toBeVisible();
    await expect(panel.getByRole("log")).toContainText("audit-hibrido-alice");
    await identity("bob");
    await expect(
      panel.getByRole("button", { name: "Adicionar conta" }),
    ).toBeVisible();
    await expect(panel.getByRole("log")).toHaveCount(0);
    await panel.getByRole("button", { name: "hibrido — Conectado" }).click();
    await expect(panel.getByRole("log")).toContainText("histórico hibrido-bob");
    await expect(panel.getByRole("log")).not.toContainText("alice");
    await expect(
      panel.getByRole("button", {
        name: "Abrir auditoria audit-hibrido-alice",
      }),
    ).toHaveCount(0);
    await identity("alice");
    await expect(
      panel.getByRole("button", { name: "Adicionar conta" }),
    ).toBeVisible();
    await panel.getByRole("button", { name: "hibrido — Conectado" }).click();
    await expect(
      panel.getByRole("button", {
        name: "Abrir auditoria audit-hibrido-alice",
      }),
    ).toBeVisible();
    await expect(panel.getByRole("log")).toContainText("audit-hibrido-alice");
    await expect(panel.getByRole("log")).not.toContainText(
      "histórico hibrido-bob",
    );
  } finally {
    await app.close();
  }
});

test("natural-language chat starts an audit, checks status, explains coverage and requests missing IDs", async () => {
  const app = await launch();
  try {
    await app.worker.evaluate(async () => {
      const w = globalThis as any;
      const base = w.fetch;
      w.messageIds = [];
      w.fetch = async (input: string, init: RequestInit = {}) => {
        const body = JSON.parse(String(init.body || "{}"));
        if (
          String(input).endsWith("/graphql") &&
          String(body.query).includes("mutation Chat")
        ) {
          const message = body.variables.message;
          w.messageIds.push(body.variables.clientMessageId);
          if (message === "Could you audit product 123?")
            return base(input, init);
          const answer =
            message === "Has my latest audit finished?"
              ? "Audit audit-hibrido: completed. Progress: 100%."
              : message === "Explain the category warning"
                ? "The category has no approved profile. General rules were applied."
                : message === "Please audit another product"
                  ? "Which product ID would you like to audit?"
                  : "Sales performance data is not available yet.";
          const entry = {
            id: crypto.randomUUID(),
            message,
            answer,
            state: "completed",
            at: new Date().toISOString(),
          };
          w.outcomeMessages.hibrido = [
            entry,
            ...(w.outcomeMessages.hibrido || []),
          ];
          return new Response(JSON.stringify({ data: { sendMessage: entry } }));
        }
        return base(input, init);
      };
      await chrome.storage.session.set({
        connections: {
          hibrido: {
            url: "http://localhost:8000",
            session: {
              account: "hibrido",
              userId: "synthetic-user",
              accessToken: "app-hibrido",
              refreshToken: "refresh-hibrido",
              expiresAt: new Date(Date.now() + 600000).toISOString(),
              capabilities: ["read", "audit", "review"],
            },
          },
        },
      });
    });
    const panel = await app.context.newPage();
    await panel.setViewportSize({ width: 390, height: 850 });
    await panel.goto("chrome-extension://" + app.id + "/panel.html");
    await panel.getByRole("button", { name: "hibrido — Conectado" }).click();
    for (const message of [
      "Could you audit product 123?",
      "Has my latest audit finished?",
      "Explain the category warning",
      "Please audit another product",
      "How is product 123 performing in sales?",
    ]) {
      await panel.getByLabel("Mensagem", { exact: true }).fill(message);
      await panel.getByRole("button", { name: "Enviar", exact: true }).click();
      await expect(
        panel.getByRole("button", { name: "Enviar", exact: true }),
      ).toBeVisible();
    }
    await expect(panel.getByRole("log")).toContainText(
      "Which product ID would you like to audit?",
    );
    await expect(panel.getByRole("log")).toContainText(
      "General rules were applied.",
    );
    await expect(panel.getByRole("log")).toContainText(
      "Sales performance data is not available yet.",
    );
    await expect(
      panel.getByRole("button", { name: "Abrir auditoria audit-hibrido" }),
    ).toBeVisible();
    expect(
      (await panel
        .getByRole("region", { name: "Chat do catálogo", exact: true })
        .boundingBox())!.height,
    ).toBe(400);
    const ids = await app.worker.evaluate(() => (globalThis as any).messageIds);
    expect(ids).toHaveLength(5);
    expect(new Set(ids).size).toBe(5);
    expect(ids.every((value: string) => /^[0-9a-f-]{36}$/.test(value))).toBe(
      true,
    );
  } finally {
    await app.close();
  }
});
