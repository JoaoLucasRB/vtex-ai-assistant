import React, { useEffect, useMemo, useRef, useState } from "react";
import { Chat, Button, AuditHistory, AuditDetails } from "@catalog/ui";
import type { Transport } from "@catalog/graphql-client";
import { adminLoginUrl, adminUrl } from "./config";
import { Notification } from "./Notification";
import { AccountActions } from "./AccountActions";
import { Disclosure } from "./Disclosure";

export async function send(type: string, data: Record<string, unknown> = {}) {
  const result = await chrome.runtime.sendMessage({ type, ...data });
  if (result.error) throw new Error(result.error);
  return result.data;
}
type Account = { account: string; connected: boolean; userId?: string };
type State = {
  accounts: Account[];
  lastAccount: string;
  warning?: string;
  notice?: string;
  pending: { account: string; expires: number } | null;
};
function DeleteAccountButton({
  account,
  disabled,
  onClick,
}: {
  account: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className="cai-delete-account"
      disabled={disabled}
      aria-label={`Apagar conta ${account}`}
      title={`Apagar conta ${account}`}
      onClick={onClick}
    >
      <svg
        aria-hidden="true"
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7" />
      </svg>
    </button>
  );
}
export function Panel() {
  const [state, setState] = useState<State>({
    accounts: [],
    lastAccount: "",
    pending: null,
  });
  const [selected, setSelected] = useState("");
  const [selectedUser, setSelectedUser] = useState("");
  const selectedIdentity = useRef({ account: "", userId: "" });
  selectedIdentity.current = { account: selected, userId: selectedUser };
  const [capabilities, setCapabilities] = useState<string[]>([]);
  const [auditId, setAuditId] = useState<string | null>(null);
  const listScroll = useRef(0);
  const [expanded, setExpanded] = useState(false);
  const [help, setHelp] = useState(false);
  const helpButton = useRef<HTMLButtonElement>(null);
  const helpClose = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (help) helpClose.current?.focus();
  }, [help]);
  function closeHelp() {
    setHelp(false);
    helpButton.current?.focus();
  }
  const [account, setAccount] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [dismissedWarning, setDismissedWarning] = useState("");
  const [context, setContext] = useState<any>(null);
  const generation = useRef(0);
  const locked = useRef(false);
  const stateRequest = useRef(0);
  useEffect(() => {
    const listener = (message: { type?: string; account?: string }) => {
      if (
        message.type !== "connection-identity-changed" ||
        message.account !== selectedIdentity.current.account
      )
        return;
      generation.current++;
      setSelected("");
      setSelectedUser("");
      setAuditId(null);
      setContext(null);
      setCapabilities([]);
      void reload().catch(() => undefined);
    };
    chrome.runtime.onMessage?.addListener(listener);
    return () => chrome.runtime.onMessage?.removeListener(listener);
  }, []);
  async function reload(refresh = false) {
    const version = ++stateRequest.current;
    const value: State = await send("state", { refresh });
    if (version === stateRequest.current) {
      setState(value);
      const current = selectedIdentity.current;
      if (
        current.account &&
        value.accounts.find((item) => item.account === current.account)
          ?.userId !== current.userId
      ) {
        generation.current++;
        setSelected("");
        setSelectedUser("");
        setAuditId(null);
        setContext(null);
        setCapabilities([]);
        setError("A identidade da conexão mudou. Selecione a conta novamente.");
      }
      if (value.notice) {
        setNotice(value.notice);
        setExpanded(false);
        setError("");
        await send("ack-notice");
      }
    }
    return value;
  }
  useEffect(() => {
    let active = true;
    locked.current = true;
    setBusy(true);
    void reload(true)
      .then((value) => {
        if (active) setAccount(value.lastAccount);
      })
      .catch(() => {
        if (active) setError("Não foi possível carregar as contas.");
      })
      .finally(() => {
        if (active) {
          locked.current = false;
          setBusy(false);
        }
      });
    return () => {
      active = false;
      generation.current++;
      stateRequest.current++;
    };
  }, []);
  async function action(work: () => Promise<void>) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    const version = generation.current;
    try {
      await work();
    } catch (e) {
      if (version === generation.current)
        setError(e instanceof Error ? e.message : "Falha na operação.");
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }
  useEffect(() => {
    if (!state.pending) return;
    let active = true,
      running = false;
    async function tick() {
      if (running) return;
      running = true;
      try {
        const result = await send("exchange");
        if (!active) return;
        if (result.notice) {
          setNotice(result.notice);
          setError("");
          setExpanded(false);
          await reload(true);
        } else await reload();
      } catch (e) {
        if (active) {
          setError(e instanceof Error ? e.message : "Falha na conexão.");
          const value = await reload().catch(() => null);
          if (value && !value.pending && active) {
            setAccount(state.pending!.account);
            setExpanded(true);
          }
        }
      } finally {
        running = false;
      }
    }
    void tick();
    const timer = setInterval(() => void tick(), 2000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [state.pending?.account, state.pending?.expires]);
  useEffect(() => {
    if (!selected) return;
    const timer = setInterval(() => {
      if (!document.hidden) void reload().catch(() => undefined);
    }, 1000);
    return () => clearInterval(timer);
  }, [selected, selectedUser]);
  async function connect(name: string) {
    const accountName = name.trim().toLowerCase();
    if (!/^[a-z0-9][a-z0-9-]{0,62}$/.test(accountName))
      throw new Error("Conta inválida.");
    if (
      !(await chrome.permissions.request({
        permissions: ["cookies"],
        origins: [new URL(adminLoginUrl(accountName)).origin + "/*"],
      }))
    )
      throw new Error("Permissão de cookies e da conta não concedida.");
    await send("connect", { account: accountName });
    await reload();
  }
  function back() {
    setAuditId(null);
    setCapabilities([]);
    generation.current++;
    setSelected("");
    setContext(null);
    setError("");
    void action(async () => {
      await reload(true);
    });
  }
  function deleteAccount(name: string) {
    void action(async () => {
      await send("delete-account", {
        account: name,
        userId: state.accounts.find((item) => item.account === name)?.userId,
      });
      if (name === selected) {
        generation.current++;
        setSelected("");
        setContext(null);
      }
      if (account === name) setAccount("");
      await reload();
      setNotice("Conta apagada");
    });
  }
  const api = useMemo<Transport>(
    () => ({
      request: async <T,>(
        query: string,
        variables?: Record<string, unknown>,
      ) => {
        const version = generation.current;
        const result = await send("graphql", {
          query,
          variables,
          account: selected,
          userId: selectedUser,
        });
        if (version !== generation.current)
          throw new Error("Conta ativa mudou.");
        return result as T;
      },
    }),
    [selected, selectedUser],
  );
  return (
    <main className="cai-app cai-extension">
      <header className="cai-brandbar">
        <div className="cai-brand">
          <img src="/smollan-logo.svg" alt="SMOLLAN" />
          <span aria-hidden="true">|</span>
          <span>VTEX AUDIT AI</span>
        </div>
        <button
          ref={helpButton}
          className="cai-icon-button cai-help-button"
          aria-label="Ajuda"
          aria-expanded={help}
          aria-controls="panel-help"
          onClick={() => setHelp(!help)}
        >
          <img
            src="/help.svg"
            alt=""
            aria-hidden="true"
            width="28"
            height="28"
          />
        </button>
      </header>
      {help && (
        <section
          id="panel-help"
          aria-label="Ajuda da extensão"
          className="cai-card cai-help"
          onKeyDown={(event) => {
            if (event.key === "Escape") closeHelp();
          }}
        >
          <button ref={helpClose} className="cai-button" onClick={closeHelp}>
            Fechar ajuda
          </button>
          <h2>Como conectar suas contas</h2>
          <ol>
            <li>
              Use Adicionar conta, informe a conta VTEX e clique em Conectar
              pelo Admin.
            </li>
            <li>
              Permita o acesso solicitado e entre na VTEX. A conexão termina
              automaticamente.
            </li>
            <li>
              Escolha uma conta conectada para abrir o agente. Clique em uma
              desconectada para reconectar.
            </li>
            <li>
              A lixeira remove a conta salva e encerra sua conexão com a
              extensão.
            </li>
          </ol>
        </section>
      )}
      <h1>Mais clareza para sua operação.</h1>
      {error && (
        <Notification
          kind="error"
          title="Não foi possível concluir"
          onClose={() => setError("")}
        >
          {error}
        </Notification>
      )}
      {notice && (
        <Notification
          kind="success"
          title={notice}
          onClose={() => setNotice("")}
        >
          {notice === "Conta apagada"
            ? "A conta foi removida desta extensão."
            : notice === "Conta adicionada"
              ? "A conta está pronta para usar na extensão."
              : notice === "Conta reconectada"
                ? "A conexão com a conta foi restabelecida."
                : undefined}
        </Notification>
      )}
      {selected ? (
        <section aria-label={`Agente da conta ${selected}`}>
          <div className="cai-agent-toolbar">
            <Button onClick={back}>Trocar Conta</Button>
            <DeleteAccountButton
              account={selected}
              disabled={busy}
              onClick={() => deleteAccount(selected)}
            />
          </div>
          <h2>{selected}</h2>
          <div hidden={!!auditId}>
            <p className="cai-muted">
              Suas conversas e auditorias são privadas nesta conta: {selected}.
            </p>
            <Chat
              key={"chat:" + selected + ":" + selectedUser}
              api={api}
              compact
              active={!auditId}
            />
            <AuditHistory
              key={"history:" + selected + ":" + selectedUser}
              api={api}
              account={selected}
              active={!auditId}
              onOpen={(id) => {
                listScroll.current = window.scrollY;
                setAuditId(id);
                window.scrollTo(0, 0);
              }}
            />
            <Button
              onClick={() =>
                void action(async () => {
                  const version = generation.current;
                  const value = await send("page-context", {
                    account: selected,
                    userId: selectedUser,
                  });
                  if (version === generation.current) setContext(value);
                })
              }
            >
              Usar esta página como contexto
            </Button>
            {context?.mismatch ? (
              <p className="cai-warning">
                Esta página pertence a {context.account}. Troque de conta para
                usar seu contexto.
              </p>
            ) : (
              context && (
                <details>
                  <summary>Contexto capturado — dados não confiáveis</summary>
                  <pre>{JSON.stringify(context, null, 2)}</pre>
                </details>
              )
            )}
            <p>
              <a href={adminUrl(selected)} target="_blank" rel="noreferrer">
                Abrir dashboard completo
              </a>
            </p>
            <Button
              disabled={busy}
              onClick={() =>
                void action(async () => {
                  await send("logout", {
                    account: selected,
                    userId: selectedUser,
                  });
                  generation.current++;
                  setSelected("");
                  setContext(null);
                  await reload(true);
                })
              }
            >
              Desconectar conta
            </Button>
          </div>
          {auditId && (
            <AuditDetails
              key={selected + ":" + selectedUser + ":" + auditId}
              api={api}
              account={selected}
              id={auditId}
              capabilities={capabilities}
              onBack={() => {
                setAuditId(null);
                requestAnimationFrame(() =>
                  window.scrollTo(0, listScroll.current),
                );
              }}
            />
          )}
        </section>
      ) : (
        <section aria-label="Contas salvas">
          <div className="cai-accounts-heading">
            <h2>
              Suas contas{" "}
              <span className="cai-count">
                {String(state.accounts.length).padStart(2, "0")}
              </span>
            </h2>
            <button
              className="cai-icon-button cai-reload-button"
              aria-label="Atualizar lista"
              title="Atualizar lista"
              aria-busy={busy}
              disabled={busy}
              onClick={() =>
                void action(async () => {
                  await reload(true);
                })
              }
            >
              <img
                src="/reload.svg"
                alt=""
                aria-hidden="true"
                width="24"
                height="24"
                className={busy ? "cai-spinning" : ""}
              />
            </button>
          </div>
          <div className="cai-account-toolbar">
            <button
              className="cai-button cai-add-account"
              aria-expanded={expanded}
              aria-controls="connect-account"
              disabled={busy || !!state.pending}
              onClick={() => setExpanded(!expanded)}
            >
              <img
                src="/add-square.svg"
                alt=""
                aria-hidden="true"
                width="22"
                height="22"
              />
              Adicionar conta
            </button>
          </div>
          {state.warning && state.warning !== dismissedWarning && (
            <Notification
              kind="warning"
              title="Atenção"
              onClose={() => setDismissedWarning(state.warning || "")}
            >
              {state.warning}
            </Notification>
          )}
          <Disclosure open={expanded}>
            <section id="connect-account" className="cai-card">
              <h2>Conectar conta VTEX</h2>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void action(() => connect(account));
                }}
              >
                <label>
                  Conta
                  <input
                    required
                    pattern={"[a-zA-Z0-9][a-zA-Z0-9\\-]{0,62}"}
                    value={account}
                    disabled={busy || !!state.pending}
                    onChange={(e) => setAccount(e.target.value)}
                  />
                </label>
                <Button type="submit" disabled={busy || !!state.pending}>
                  {error ? "Tentar novamente" : "Conectar pelo Admin"}
                </Button>
              </form>
            </section>
          </Disclosure>
          {state.pending && (
            <section
              aria-label="Conexão em andamento"
              className="cai-card cai-connection"
            >
              <p role="status">
                <span className="cai-spinner" aria-hidden="true" />
                Aguardando login no Admin de {state.pending.account}…
              </p>
              <Button
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    await send("cancel");
                    await reload();
                  })
                }
              >
                Cancelar
              </Button>
            </section>
          )}
          {!busy && !state.accounts.length && !state.pending && (
            <div className="cai-empty-state">
              <h3>Nenhuma conta salva.</h3>
              <p>Conecte uma conta para começar</p>
            </div>
          )}
          <ul className="cai-account-list">
            {state.accounts.map((item) => (
              <li key={item.account} className="cai-account-item">
                <AccountActions
                  account={item.account}
                  disabled={busy || !!state.pending}
                  onDelete={() => deleteAccount(item.account)}
                />
                <button
                  className="cai-account-row"
                  disabled={busy || !!state.pending}
                  aria-label={`${item.account} — ${item.connected ? "Conectado" : "Desconectado"}`}
                  onClick={() =>
                    void action(async () => {
                      if (!item.connected) {
                        await connect(item.account);
                        return;
                      }
                      const version = generation.current;
                      try {
                        const result = await send("select", {
                          account: item.account,
                          userId: item.userId,
                        });
                        if (version === generation.current) {
                          generation.current++;
                          setContext(null);
                          setAuditId(null);
                          setCapabilities(result.capabilities || []);
                          setSelected(item.account);
                          setSelectedUser(result.userId);
                          setNotice("");
                        }
                      } catch (e) {
                        await reload();
                        throw e;
                      }
                    })
                  }
                >
                  <span className="cai-account-identity">
                    <span className="cai-avatar" aria-hidden="true">
                      {item.account.charAt(0).toUpperCase()}
                    </span>
                    <span className="cai-account-name">
                      <strong>{item.account}</strong>
                      <span
                        className={`cai-account-status ${item.connected ? "is-connected" : ""}`}
                      >
                        <span aria-hidden="true" className="cai-status-dot" />
                        {item.connected ? "Conectado" : "Desconectado"}
                      </span>
                    </span>
                  </span>
                  <span aria-hidden="true" className="cai-account-chevron">
                    ›
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {!selected && (
        <footer className="cai-panel-footer">
          <svg
            aria-hidden="true"
            className="cai-footer-art"
            viewBox="0 0 240 70"
            fill="none"
            stroke="currentColor"
          >
            <path d="M30 45 85 20 145 48 210 18" />
            <circle cx="30" cy="45" r="8" />
            <circle cx="85" cy="20" r="12" />
            <circle cx="145" cy="48" r="10" />
            <circle cx="210" cy="18" r="8" />
            <path d="m79 20 4 4 8-9m48 33 4 4 8-9" strokeWidth="2" />
          </svg>
          <p>Uma visão mais clara da sua operação.</p>
          <div className="cai-secure">
            <svg
              aria-hidden="true"
              width="14"
              height="16"
              viewBox="0 0 16 18"
              fill="none"
              stroke="currentColor"
            >
              <rect x="2" y="8" width="12" height="9" rx="2" />
              <path d="M5 8V4a3 3 0 0 1 6 0v4" />
            </svg>{" "}
            Conexão segura com a VTEX
          </div>
        </footer>
      )}
    </main>
  );
}
