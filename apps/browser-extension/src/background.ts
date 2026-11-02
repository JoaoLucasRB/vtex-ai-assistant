import type { Session } from "@catalog/graphql-client";
import { BACKEND_URL, adminLoginUrl, resolveBackendUrl } from "./config";
type Connection = { url: string; session: Session };
type Pending = {
  backendUrl?: string;
  flow: "cookie";
  code: string;
  verifier: string;
  account: string;
  expires: number;
  tabId?: number;
  storeId?: string;
};
const storage = chrome.storage.session;
let mutations: Promise<unknown> = Promise.resolve();
function mutate<T>(work: () => Promise<T>): Promise<T> {
  const result = mutations.then(work, work);
  mutations = result.catch(() => undefined);
  return result;
}
chrome.storage.onChanged?.addListener((changes, area) => {
  if (area !== "session" || !changes.connections) return;
  const before = (changes.connections.oldValue || {}) as Record<
    string,
    Connection
  >;
  const after = (changes.connections.newValue || {}) as Record<
    string,
    Connection
  >;
  for (const account of new Set([
    ...Object.keys(before),
    ...Object.keys(after),
  ])) {
    if (before[account]?.session.userId !== after[account]?.session.userId) {
      void chrome.runtime
        .sendMessage({ type: "connection-identity-changed", account })
        .catch(() => undefined);
    }
  }
});
void storage.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" });
void chrome.storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" });
void chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
async function state() {
  const s = await storage.get([
    "connections",
    "selected",
    "pending",
    "completionNotice",
    "loginWarning",
  ]);
  const saved = await chrome.storage.local.get(["accounts", "lastAccount"]);
  const connections = (s.connections || {}) as Record<string, Connection>;
  const names = Array.isArray(saved.accounts)
    ? saved.accounts.filter((a): a is string => typeof a === "string")
    : [];
  const accounts = [
    ...new Set<string>([...names, ...Object.keys(connections)]),
  ].sort();
  if (accounts.length !== names.length)
    await chrome.storage.local.set({ accounts });
  let pending = s.pending as Pending | undefined;
  if (pending && pending.flow !== "cookie") {
    const old = pending;
    await storage.remove("pending");
    await storage.remove("loginWarning");
    await storage.set({
      loginWarning: "O login foi atualizado. Inicie a conexão novamente.",
    });
    void request(BACKEND_URL + "/auth/extension/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: old.code, verifier: old.verifier }),
    }).catch(() => undefined);
    pending = undefined;
  }
  return {
    connections,
    accounts,
    selected: s.selected as string | undefined,
    pending,
    lastAccount: saved.lastAccount as string | undefined,
    completionNotice: s.completionNotice as string | undefined,
    loginWarning: s.loginWarning as string | undefined,
  };
}
async function request(url: string, init: RequestInit = {}) {
  return fetch(url, {
    ...init,
    redirect: "error",
    credentials: "omit",
    signal: AbortSignal.timeout(45000),
  });
}
class InvalidSession extends Error {}
async function rotateSession(connection: Connection) {
  if (Date.parse(connection.session.expiresAt) < Date.now() + 30000) {
    const response = await request(connection.url + "/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: connection.session.refreshToken }),
    });
    if ([401, 403].includes(response.status))
      throw new InvalidSession("Reconecte esta conta no Admin.");
    if (!response.ok)
      throw new Error("Atualização indisponível. Tente novamente.");
    const renewed: Session = await response.json();
    if (
      renewed.account !== connection.session.account ||
      renewed.userId !== connection.session.userId
    )
      throw new InvalidSession("Conta inválida.");
    await mutate(async () => {
      const s = await state();
      if (
        s.connections[renewed.account]?.session.refreshToken ===
        connection.session.refreshToken
      ) {
        connection.session = renewed;
        s.connections[renewed.account] = connection;
        await storage.set({ connections: s.connections });
      } else throw new InvalidSession("A conexão mudou. Tente novamente.");
    });
  }
  return connection.session;
}
const refreshes = new Map<string, Promise<Session>>();
async function sessionFor(connection: Connection): Promise<Session> {
  const key = connection.session.account;
  const current = refreshes.get(key);
  if (current) return current;
  const pending = rotateSession(connection);
  refreshes.set(key, pending);
  try {
    return await pending;
  } finally {
    refreshes.delete(key);
  }
}
async function validate(connection: Connection) {
  const session = await sessionFor(connection);
  const response = await request(connection.url + "/auth/session", {
    method: "POST",
    headers: { Authorization: "Bearer " + session.accessToken },
  });
  if ([401, 403].includes(response.status))
    throw new InvalidSession("Reconecte esta conta no Admin.");
  if (!response.ok)
    throw new Error("Atualização indisponível. Tente novamente.");
  const checked = await response.json();
  if (checked.account !== session.account || checked.userId !== session.userId)
    throw new InvalidSession("Conta inválida.");
  if (Array.isArray(checked.capabilities))
    await mutate(async () => {
      const current = await state();
      const saved = current.connections[session.account];
      if (saved?.session.refreshToken === session.refreshToken) {
        saved.session.capabilities = checked.capabilities;
        connection.session.capabilities = checked.capabilities;
        await storage.set({ connections: current.connections });
      }
    });
}
async function forget(account: string, expected?: Connection) {
  await mutate(async () => {
    const s = await state();
    if (
      expected &&
      s.connections[account]?.session.refreshToken !==
        expected.session.refreshToken
    )
      return;
    delete s.connections[account];
    await storage.set({
      connections: s.connections,
      selected: s.selected === account ? undefined : s.selected,
    });
  });
}
async function metadata(refresh = false) {
  let s = await state();
  let warning = "";
  if (refresh)
    for (const account of s.accounts) {
      if (!s.connections[account]) continue;
      try {
        await validate(s.connections[account]);
      } catch (error) {
        if (error instanceof InvalidSession)
          await forget(account, s.connections[account]);
        else
          warning =
            "Atualização indisponível. Verifique o backend e tente novamente.";
      }
    }
  s = await state();
  return {
    accounts: s.accounts.map((account) => ({
      account,
      connected: !!s.connections[account],
      userId: s.connections[account]?.session.userId,
    })),
    lastAccount: s.lastAccount || "",
    warning: warning || s.loginWarning || "",
    pending: s.pending
      ? { account: s.pending.account, expires: s.pending.expires }
      : null,
    notice: s.completionNotice,
  };
}
let connecting = false;
let exchanging: Promise<unknown> | undefined;
async function cancel() {
  const p = await mutate(async () => {
    const pending = (await state()).pending;
    await storage.remove("pending");
    return pending;
  });
  if (p)
    await request((p.backendUrl || BACKEND_URL) + "/auth/extension/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: p.code, verifier: p.verifier }),
    }).catch(() => undefined);
}
async function exchange() {
  const p = (await state()).pending;
  if (!p) return {};
  if (p.expires <= Date.now()) {
    await cancel();
    throw new Error("Conexão expirada. Tente novamente.");
  }
  if (p.tabId === undefined) return {};
  const tab = await chrome.tabs.get(p.tabId).catch(() => null);
  if (!tab) {
    await cancel();
    throw new Error("A aba de login foi fechada. Tente novamente.");
  }
  if (tab.incognito) {
    await cancel();
    throw new Error("Login em modo anônimo não é suportado.");
  }
  const expected = new URL(adminLoginUrl(p.account));
  if (!tab.url) return {};
  const actual = new URL(tab.url);
  if (
    actual.origin !== expected.origin ||
    !(actual.pathname === "/admin" || actual.pathname.startsWith("/admin/"))
  )
    return {};
  if (
    !(await chrome.permissions.contains({
      permissions: ["cookies"],
      origins: [expected.origin + "/*"],
    }))
  ) {
    await cancel();
    throw new Error("Permissão de cookies ou da conta não concedida.");
  }
  const stores = await chrome.cookies.getAllCookieStores();
  const store = stores.find((item) => item.tabIds.includes(p.tabId!));
  if (!store || (p.storeId && p.storeId !== store.id)) {
    await cancel();
    throw new Error("O perfil de login mudou. Inicie novamente.");
  }
  if (!p.storeId)
    await mutate(async () => {
      const current = (await state()).pending;
      if (current?.code === p.code)
        await storage.set({ pending: { ...current, storeId: store.id } });
    });
  const cookie = await chrome.cookies.get({
    url: expected.href,
    name: "VtexIdclientAutCookie",
    storeId: store.id,
  });
  if (!cookie?.value) return {};
  const cookieDomain = cookie.domain.replace(/^\./, "");
  if (
    cookie.name !== "VtexIdclientAutCookie" ||
    cookie.storeId !== store.id ||
    !cookie.secure ||
    !cookie.httpOnly ||
    !(
      expected.hostname === cookieDomain ||
      expected.hostname.endsWith("." + cookieDomain)
    )
  )
    throw new Error("Cookie Admin fora do contexto da conta.");
  const current = (await state()).pending;
  if (current?.code !== p.code) return {};
  const response = await request(
    (p.backendUrl || BACKEND_URL) + "/auth/extension/cookie/complete",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code: p.code,
        verifier: p.verifier,
        token: cookie.value,
      }),
    },
  );
  if (response.status === 401) return {};
  if (!response.ok) {
    if ([400, 403].includes(response.status)) await cancel();
    throw new Error(
      response.status === 403
        ? "A conta ou as permissões VTEX não permitem a conexão."
        : "Não foi possível validar a sessão VTEX. Tente novamente.",
    );
  }
  const session: Session = await response.json();
  const committed = await mutate(async () => {
    const s = await state();
    if (s.pending?.code !== p.code || session.account !== p.account) {
      return false;
    }
    s.connections[session.account] = {
      url: p.backendUrl || BACKEND_URL,
      session,
    };
    await storage.set({ connections: s.connections });
    await chrome.storage.local.set({
      accounts: [...new Set([...s.accounts, p.account])].sort(),
      lastAccount: p.account,
    });
    await storage.remove("pending");
    await storage.set({
      completionNotice: s.accounts.includes(p.account)
        ? "Conta reconectada"
        : "Conta adicionada",
    });
    await storage.remove("loginWarning");
    return true;
  });
  if (!committed) {
    await request((p.backendUrl || BACKEND_URL) + "/auth/logout", {
      method: "POST",
      headers: { Authorization: "Bearer " + session.accessToken },
    });
    throw new Error("Tentativa cancelada ou conta diferente da solicitada.");
  }
  await registerWidget(p.account).catch(() => undefined);
  return { notice: (await state()).completionNotice };
}
async function handle(message: any, sender: chrome.runtime.MessageSender) {
  if (message.type === "open") {
    if (sender.tab?.id) await chrome.sidePanel.open({ tabId: sender.tab.id });
    return {};
  }
  if (sender.url !== chrome.runtime.getURL("panel.html"))
    throw new Error("Origem não autorizada.");
  const s = await state();
  if (message.type === "state") return metadata(!!message.refresh);
  if (message.type === "ack-notice") {
    await storage.remove("completionNotice");
    return {};
  }
  if (message.type === "select") {
    if (!s.connections[message.account])
      throw new Error("Conta não conectada.");
    if (message.userId !== s.connections[message.account].session.userId)
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    try {
      await validate(s.connections[message.account]);
    } catch (e) {
      if (e instanceof InvalidSession)
        await forget(message.account, s.connections[message.account]);
      throw e;
    }
    const current = await state();
    if (current.connections[message.account]?.session.userId !== message.userId)
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    await storage.set({ selected: message.account });
    await chrome.storage.local.set({ lastAccount: message.account });
    return {
      capabilities: s.connections[message.account].session.capabilities,
      userId: s.connections[message.account].session.userId,
    };
  }
  if (message.type === "connect") {
    if (connecting || s.pending)
      throw new Error("Já existe uma conexão em andamento.");
    const account = String(message.account).trim().toLowerCase();
    if (!/^[a-z0-9][a-z0-9-]{0,62}$/.test(account))
      throw new Error("Conta inválida.");
    connecting = true;
    try {
      const verifier =
        crypto.randomUUID().replaceAll("-", "") +
        crypto.randomUUID().replaceAll("-", "");
      const hash = await crypto.subtle.digest(
        "SHA-256",
        new TextEncoder().encode(verifier),
      );
      const challenge = btoa(String.fromCharCode(...new Uint8Array(hash)))
        .replaceAll("+", "-")
        .replaceAll("/", "_")
        .replaceAll("=", "");
      if (sender.tab?.incognito || chrome.extension.inIncognitoContext)
        throw new Error("Login em modo anônimo não é suportado.");
      if (
        !(await chrome.permissions.contains({
          permissions: ["cookies"],
          origins: [new URL(adminLoginUrl(account)).origin + "/*"],
        }))
      )
        throw new Error("Permissão de cookies ou da conta não concedida.");
      const backendUrl = await resolveBackendUrl();
      const response = await request(
        backendUrl + "/auth/extension/cookie/start",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ challenge, account }),
        },
      );
      if (!response.ok) throw new Error("Não foi possível iniciar conexão.");
      const { code, expiresIn } = await response.json();
      const pending: Pending = {
        backendUrl,
        flow: "cookie",
        code,
        verifier,
        account,
        expires: Date.now() + expiresIn * 1000,
      };
      await storage.remove("loginWarning");
      await storage.set({ pending });
      const tab = await chrome.tabs.create({ url: adminLoginUrl(account) });
      if (tab.id === undefined)
        throw new Error("Não foi possível abrir o Admin.");
      await mutate(async () => {
        if ((await state()).pending?.code === code)
          await storage.set({ pending: { ...pending, tabId: tab.id } });
      });
      void advanceLogin();
      return {};
    } catch (e) {
      await cancel();
      throw e;
    } finally {
      connecting = false;
    }
  }
  if (message.type === "exchange") {
    if (!exchanging)
      exchanging = exchange().finally(() => {
        exchanging = undefined;
      });
    return exchanging;
  }
  if (message.type === "cancel") {
    await cancel();
    return {};
  }
  if (message.type === "logout") {
    const c = s.selected ? s.connections[s.selected] : undefined;
    if (
      c &&
      (message.account !== s.selected || message.userId !== c.session.userId)
    )
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    if (c) {
      const response = await request(c.url + "/auth/logout", {
        method: "POST",
        headers: { Authorization: "Bearer " + c.session.accessToken },
      });
      if (!response.ok && ![401, 403].includes(response.status))
        throw new Error("Não foi possível desconectar. Tente novamente.");
      await forget(s.selected!, c);
    }
    return {};
  }
  if (message.type === "delete-account") {
    const account = String(message.account);
    if (!s.accounts.includes(account)) throw new Error("Conta não encontrada.");
    if (s.pending?.account === account)
      throw new Error("Cancele a conexão antes de apagar a conta.");
    const connection = s.connections[account];
    if (connection && connection.session.userId !== message.userId)
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    if (connection) {
      let session: Session | undefined;
      try {
        session = await sessionFor(connection);
      } catch (error) {
        if (!(error instanceof InvalidSession)) throw error;
      }
      if (session) {
        const response = await request(connection.url + "/auth/logout", {
          method: "POST",
          headers: { Authorization: "Bearer " + session.accessToken },
        });
        if (!response.ok && ![401, 403].includes(response.status))
          throw new Error("Não foi possível apagar a conta. Tente novamente.");
      }
    }
    await mutate(async () => {
      const current = await state();
      if (
        current.pending?.account === account ||
        current.connections[account]?.session.refreshToken !==
          connection?.session.refreshToken
      )
        throw new Error("A conexão mudou. Tente novamente.");
      delete current.connections[account];
      await storage.set({
        connections: current.connections,
        selected: current.selected === account ? undefined : current.selected,
      });
      await chrome.storage.local.set({
        accounts: current.accounts.filter((name) => name !== account),
        lastAccount:
          current.lastAccount === account ? "" : current.lastAccount || "",
      });
    });
    await chrome.scripting
      .unregisterContentScripts({ ids: ["catalog-account-" + account] })
      .catch(() => undefined);
    await chrome.permissions
      .remove({ origins: [new URL(adminLoginUrl(account)).origin + "/*"] })
      .catch(() => undefined);
    return {};
  }
  if (message.type === "graphql") {
    if (message.account !== s.selected)
      throw new Error("Conta ativa mudou. Repita a operação.");
    const c = s.selected ? s.connections[s.selected] : undefined;
    if (!c) throw new Error("Conecte uma conta.");
    if (message.userId !== c.session.userId)
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    const session = await sessionFor(c);
    if (
      (await state()).connections[session.account]?.session.userId !==
      message.userId
    )
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    const response = await fetch(c.url + "/graphql", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: "Bearer " + session.accessToken,
      },
      body: JSON.stringify({
        query: message.query,
        variables: message.variables,
      }),
    });
    const result = await response.json();
    if (
      (await state()).connections[session.account]?.session.userId !==
      message.userId
    )
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    if (!response.ok || result.errors)
      throw new Error(result.errors?.[0]?.message || "Falha na operação");
    return result.data;
  }
  if (message.type === "page-context") {
    if (
      message.account !== s.selected ||
      message.userId !== s.connections[s.selected || ""]?.session.userId
    )
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    const [tab] = await chrome.tabs.query({
      active: true,
      currentWindow: true,
    });
    if (
      (await state()).connections[message.account]?.session.userId !==
      message.userId
    )
      throw new Error("Identidade ativa mudou. Selecione a conta novamente.");
    if (!tab?.id || !tab.url) throw new Error("Página indisponível.");
    const url = new URL(tab.url);
    const match = url.hostname.match(
      /^(?:[a-z0-9-]+--)?([a-z0-9-]+)\.myvtex\.com$/,
    );
    const account = match?.[1];
    if (account && account !== s.selected)
      return { mismatch: true, account, connected: !!s.connections[account] };
    const productId = url.pathname.match(/(?:product|produto)\/(\d+)/i)?.[1];
    // activeTab is granted only by an explicit toolbar invocation. Handle denial gracefully.
    const result = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => ({
        title: document.title,
        text: document.body.innerText.slice(0, 4000),
      }),
    });
    return {
      account,
      productId,
      url: url.origin + url.pathname,
      ...result[0]?.result,
    };
  }
  throw new Error("Operação desconhecida.");
}
chrome.tabs.onRemoved.addListener((tabId) => {
  void state().then((s) => {
    if (s.pending?.tabId === tabId) return cancel();
  });
});
chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (!change.url && change.status !== "complete") return;
  void state().then((s) => {
    if (s.pending?.tabId === tabId) return advanceLogin();
  });
});
let cookieListenerBound = false;
function bindCookieListener() {
  if (cookieListenerBound || !chrome.cookies?.onChanged) return;
  chrome.cookies.onChanged.addListener((change) => {
    if (change.cookie.name !== "VtexIdclientAutCookie") return;
    void state().then((s) => {
      const p = s.pending;
      if (!p || (p.storeId && p.storeId !== change.cookie.storeId)) return;
      const host = new URL(adminLoginUrl(p.account)).hostname;
      const domain = change.cookie.domain.replace(/^\./, "");
      if (host === domain || host.endsWith("." + domain)) return advanceLogin();
    });
  });
  cookieListenerBound = true;
}
chrome.permissions.onAdded.addListener(() => {
  bindCookieListener();
  void advanceLogin();
});
bindCookieListener();
async function advanceLogin() {
  if (!exchanging)
    exchanging = exchange().finally(() => {
      exchanging = undefined;
    });
  try {
    return await exchanging;
  } catch (error) {
    await storage.set({
      loginWarning:
        error instanceof Error && error.name === "Error"
          ? error.message
          : "Não foi possível validar o login. Tente novamente.",
    });
  }
}
async function registerWidget(account: string) {
  const origin = new URL(adminLoginUrl(account)).origin;
  if (!(await chrome.permissions.contains({ origins: [origin + "/*"] })))
    return;
  const id = "catalog-account-" + account;
  const scripts = await chrome.scripting.getRegisteredContentScripts({
    ids: [id],
  });
  if (!scripts.length)
    await chrome.scripting.registerContentScripts([
      {
        id,
        js: ["content.js"],
        matches: [origin + "/admin", origin + "/admin/*"],
        allFrames: false,
        persistAcrossSessions: true,
      },
    ]);
}
void state().then(async (s) => {
  for (const account of s.accounts)
    await registerWidget(account).catch(() => undefined);
  if (s.pending) await advanceLogin();
});
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  void handle(message, sender)
    .then((data) => sendResponse({ data }))
    .catch((e) =>
      sendResponse({
        error:
          e instanceof TypeError
            ? "Backend indisponível. Tente novamente."
            : e?.constructor === Error
              ? e.message
              : "Falha na operação. Tente novamente.",
      }),
    );
  return true;
});
