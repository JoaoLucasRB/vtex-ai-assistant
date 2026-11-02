import React, { useEffect, useRef, useState } from "react";
import {
  Audit,
  Finding,
  Page,
  Transport,
  operations,
  analysisLabels,
} from "@catalog/graphql-client";
import { Button } from "../../atoms/Button";
import { Status } from "../../atoms/Status";
import { Chat } from "../chat/Chat";
import { Settings } from "../settings/Settings";
import { AuditResults } from "./AuditResults";
import { CollectionControls } from "./CollectionControls";
export function Dashboard(props: {
  api: Transport;
  account: string;
  capabilities: string[];
  userId?: string;
}) {
  return (
    <DashboardView
      key={props.account + ":" + (props.userId || "")}
      {...props}
    />
  );
}
function DashboardView({
  api,
  account,
  capabilities,
}: {
  api: Transport;
  account: string;
  capabilities: string[];
}) {
  const [page, setPage] = useState<Page>({
    nodes: [],
    endCursor: null,
    hasNextPage: false,
  });
  const [selected, setSelected] = useState<Audit | null>(null);
  const [ids, setIds] = useState("");
  const [analysis, setAnalysis] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState("audits");
  const epoch = useRef(0);
  useEffect(() => {
    epoch.current++;
    setPage({ nodes: [], endCursor: null, hasNextPage: false });
    setSelected(null);
    setError("");
  }, [account, api]);
  async function action(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Falha na operação");
    } finally {
      setBusy(false);
    }
  }
  async function load(after?: string) {
    const version = epoch.current;
    const result = await api.request<{ audits: Page }>(operations.audits, {
      after,
    });
    if (version === epoch.current)
      setPage((p) => ({
        ...result.audits,
        nodes: after
          ? [...p.nodes, ...result.audits.nodes]
          : result.audits.nodes,
      }));
  }
  useEffect(() => {
    let active = true;
    async function tick() {
      if (document.hidden || !active) return;
      try {
        await load();
        if (selected) {
          const version = epoch.current;
          const result = await api.request<{ audit: Audit }>(operations.audit, {
            id: selected.id,
          });
          if (active && version === epoch.current) setSelected(result.audit);
        }
      } catch (e) {
        if (active)
          setError(e instanceof Error ? e.message : "Sessão indisponível");
      }
    }
    void tick();
    const timer = setInterval(() => void tick(), 3000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [api, account, selected?.id]);
  async function preview(f: Finding) {
    const result = await api.request<{
      previewWrite: { id: string; before: string; after: string };
    }>(operations.preview, { audit: selected!.id, finding: f.id });
    const value = result.previewWrite;
    if (
      window.confirm(
        "Aplicar na VTEX?\nAntes: " + value.before + "\nDepois: " + value.after,
      )
    )
      await api.request(operations.apply, { id: value.id, value: value.after });
  }
  return (
    <main className="cai-app">
      <header className="cai-header">
        <div>
          <p className="cai-eyebrow">VTEX CATALOG AI</p>
          <h1>Seu catálogo, com mais clareza.</h1>
          <p>Audite informações. Revise evidências. Publique com confiança.</p>
        </div>
        <span className="cai-account">{account}</span>
      </header>
      <nav aria-label="Seções">
        <Button
          onClick={() => setTab("audits")}
          aria-pressed={tab === "audits"}
        >
          Auditorias
        </Button>
        <Button onClick={() => setTab("chat")} aria-pressed={tab === "chat"}>
          Assistente
        </Button>
        {capabilities.includes("admin") && (
          <Button onClick={() => setTab("settings")}>
            Regras e configurações
          </Button>
        )}
      </nav>
      {error && (
        <p role="alert" className="cai-error">
          {error}
        </p>
      )}
      {tab === "chat" ? (
        <Chat api={api} />
      ) : tab === "settings" ? (
        <Settings api={api} />
      ) : (
        <>
          <section className="cai-card">
            <h2>Nova auditoria</h2>
            {capabilities.includes("audit") && <CollectionControls api={api} />}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void action(async () => {
                  const result = await api.request<{ startAudit: Audit }>(
                    operations.start,
                    {
                      ids: ids.split(/[ ,;]+/).filter(Boolean),
                      key: crypto.randomUUID(),
                      analyses: [analysis],
                      parameters: postalCode ? { postalCode } : {},
                    },
                  );
                  setSelected(result.startAudit);
                  await load();
                });
              }}
            >
              <label>
                IDs dos produtos{" "}
                <input
                  value={ids}
                  onChange={(e) => setIds(e.target.value)}
                  placeholder="123, 456, 789"
                  required
                />
              </label>
              <label>
                Tipo de análise{" "}
                <select
                  required
                  value={analysis}
                  onChange={(e) => setAnalysis(e.target.value)}
                >
                  <option value="">Selecione uma análise</option>
                  {Object.entries(analysisLabels).map(([type, label]) => (
                    <option key={type} value={type}>
                      {label}
                    </option>
                  ))}
                  <option value="complete">Auditoria completa</option>
                </select>
              </label>
              {(analysis === "complete" ||
                analysis === "delivery_eligibility") && (
                <label>
                  CEP{" "}
                  <input
                    value={postalCode}
                    onChange={(e) => setPostalCode(e.target.value)}
                    pattern="[0-9]{8}"
                    required={analysis === "delivery_eligibility"}
                    placeholder="00000000"
                  />
                </label>
              )}
              <Button
                disabled={busy || !capabilities.includes("audit")}
                type="submit"
              >
                Iniciar análise
              </Button>
            </form>
            <p className="cai-muted">
              Até 100 produtos. Nenhuma alteração é aplicada pela auditoria.
            </p>
          </section>
          <div className="cai-grid">
            <aside className="cai-card">
              <h2>Auditorias recentes</h2>
              {!page.nodes.length && (
                <p className="cai-muted">
                  As análises da conta aparecerão aqui.
                </p>
              )}
              {page.nodes.map((a) => (
                <button
                  className={
                    "cai-job " + (selected?.id === a.id ? "selected" : "")
                  }
                  key={a.id}
                  onClick={() => {
                    setSelected(a);
                  }}
                >
                  <Status state={a.state} />
                  <span>{a.id.slice(0, 8)}</span>
                  <progress max={1} value={a.results.progress || 0} />
                </button>
              ))}
              {page.hasNextPage && (
                <Button
                  onClick={() => void action(() => load(page.endCursor!))}
                >
                  Carregar mais
                </Button>
              )}
            </aside>
            <section className="cai-card">
              <h2>
                {selected ? "Resultados da análise" : "Comece por um produto"}
              </h2>
              {!selected ? (
                <p>
                  Informe os IDs para verificar completude, especificações,
                  consistência, texto e SEO.
                </p>
              ) : (
                <>
                  {["queued", "running"].includes(selected.state) && (
                    <Button
                      disabled={busy || selected.cancelRequested}
                      onClick={() =>
                        void action(async () => {
                          await api.request(operations.cancel, {
                            id: selected.id,
                          });
                        })
                      }
                    >
                      {selected.cancelRequested
                        ? "Cancelamento solicitado"
                        : "Cancelar"}
                    </Button>
                  )}
                  <AuditResults
                    api={api}
                    audit={selected}
                    capabilities={capabilities}
                    extraAction={(f) =>
                      capabilities.includes("write") ? (
                        <Button
                          disabled={busy}
                          onClick={() => void action(() => preview(f))}
                        >
                          Prévia de escrita
                        </Button>
                      ) : null
                    }
                  />
                </>
              )}
            </section>
          </div>
        </>
      )}
    </main>
  );
}
