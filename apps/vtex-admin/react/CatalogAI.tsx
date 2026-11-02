import React, { useEffect, useMemo, useState } from "react";
import { useRuntime } from "vtex.render-runtime";
import { Dashboard, Button } from "./vendor/ui";
import { createClient, Session } from "./vendor/graphql-client";
import "./styles.generated.css";
import { sessionError } from "./session-error";
import { completeExtensionLogin } from "./extension-login";
export default function CatalogAI() {
  const { account } = useRuntime();
  const [connection, setConnection] = useState<{
    url: string;
    session: Session;
  } | null>(null);
  const [identityEpoch, setIdentityEpoch] = useState(0);
  const [error, setError] = useState("");
  const [approved, setApproved] = useState(false);
  const [extensionStatus, setExtensionStatus] = useState("");
  const [extensionCode] = useState(() =>
    new URLSearchParams(location.search).get("extension_code"),
  );
  const [automatic] = useState(
    () => new URLSearchParams(location.search).get("extension_flow") === "auto",
  );
  useEffect(() => {
    if (!connection || !extensionCode || !automatic) return;
    const controller = new AbortController();
    setExtensionStatus("Conectando extensão…");
    completeExtensionLogin(connection, extensionCode, controller.signal)
      .then(() => {
        if (!controller.signal.aborted)
          setExtensionStatus("Extensão conectada");
      })
      .catch((e) => {
        if (!controller.signal.aborted) setExtensionStatus(e.message);
      });
    return () => controller.abort();
  }, [connection, extensionCode, automatic]);
  useEffect(() => {
    const refreshIdentity = () => {
      if (!document.hidden) setIdentityEpoch((value) => value + 1);
    };
    window.addEventListener("focus", refreshIdentity);
    return () => window.removeEventListener("focus", refreshIdentity);
  }, []);
  useEffect(() => {
    let active = true;
    setConnection(null);
    setError("");
    setApproved(false);
    fetch("/_v/catalog-ai/session", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    })
      .then(async (response) => {
        if (!response.ok) {
          const diagnostic = await response.json().catch(() => null);
          throw new Error(sessionError(response.status, diagnostic));
        }
        const value = await response.json();
        if (value.session.account !== account)
          throw new Error("A conta validada difere da página atual.");
        if (active) setConnection(value);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [account, identityEpoch]);
  const api = useMemo(
    () =>
      connection
        ? createClient(connection.url, async () => {
            const expectedUser = connection.session.userId;
            if (Date.parse(connection.session.expiresAt) < Date.now() + 30000) {
              const response = await fetch(connection.url + "/auth/refresh", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  refresh_token: connection.session.refreshToken,
                }),
              });
              if (!response.ok)
                throw new Error("Sessão expirada. Recarregue o app.");
              const renewed = await response.json();
              if (
                renewed.account !== account ||
                renewed.userId !== expectedUser
              ) {
                setConnection(null);
                throw new Error(
                  "A identidade da sessão mudou. Recarregue o app.",
                );
              }
              connection.session = renewed;
            }
            return connection.session;
          })
        : null,
    [connection],
  );
  const code = extensionCode;
  return (
    <>
      {error ? (
        <main className="cai-app">
          <p role="alert" className="cai-error">
            {error}
          </p>
        </main>
      ) : !api || !connection ? (
        <main className="cai-app">Validando identidade e conta VTEX…</main>
      ) : (
        <>
          {automatic && extensionStatus && (
            <p role="status" className="cai-app">
              {extensionStatus}
            </p>
          )}
          {code && !automatic && (
            <section className="cai-app">
              <h2>Conectar extensão à conta {account}</h2>
              <p>Aprove somente se você iniciou esta conexão na extensão.</p>
              <Button
                disabled={approved}
                onClick={async () => {
                  try {
                    const response = await fetch(
                      connection.url + "/auth/extension/approve",
                      {
                        method: "POST",
                        headers: {
                          "Content-Type": "application/json",
                          Authorization:
                            "Bearer " + connection.session.accessToken,
                        },
                        body: JSON.stringify({ code }),
                      },
                    );
                    if (!response.ok)
                      throw new Error("Código inválido ou expirado.");
                    setApproved(true);
                  } catch (e) {
                    setError(String(e));
                  }
                }}
              >
                {approved
                  ? "Conexão aprovada — volte à extensão"
                  : "Aprovar conexão"}
              </Button>
            </section>
          )}
          <Dashboard
            key={account + ":" + connection.session.userId}
            api={api}
            account={account}
            capabilities={connection.session.capabilities}
            userId={connection.session.userId}
          />
        </>
      )}
    </>
  );
}
