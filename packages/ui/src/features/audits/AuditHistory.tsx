import React, { useEffect, useRef, useState } from "react";
import {
  Audit,
  AuditHistoryPage,
  AuditSummary,
  Transport,
  operations,
  analysisLabels,
} from "@catalog/graphql-client";
import { Button } from "../../atoms/Button";
import { Status } from "../../atoms/Status";
import { AuditResults } from "./AuditResults";
import { CollectionControls } from "./CollectionControls";

export function auditDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Data indisponível"
    : new Intl.DateTimeFormat("pt-BR", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(date);
}
type HistoryProps = {
  api: Transport;
  account: string;
  active: boolean;
  onOpen: (id: string) => void;
};
export function AuditHistory(props: HistoryProps) {
  return <History key={props.account} {...props} />;
}
function History({
  api,
  account,
  active,
  onOpen,
}: {
  api: Transport;
  account: string;
  active: boolean;
  onOpen: (id: string) => void;
}) {
  const [page, setPage] = useState<AuditHistoryPage>({
    nodes: [],
    endCursor: null,
    hasNextPage: false,
  });
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const epoch = useRef(0);
  const view = useRef(active);
  view.current = active;
  const olderLoaded = useRef(false);
  useEffect(() => {
    epoch.current++;
    return () => {
      epoch.current++;
    };
  }, [api, account]);
  async function load(after?: string) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    const version = epoch.current;
    try {
      const result = await api.request<{ audits: AuditHistoryPage }>(
        operations.auditHistory,
        { after },
      );
      if (version !== epoch.current) return;
      const incoming = result.audits;
      if (!incoming || !Array.isArray(incoming.nodes))
        throw new Error("Resposta de histórico inválida.");
      if (incoming.nodes.some((row) => row.account !== account))
        throw new Error("Conta do histórico divergente.");
      setPage((previous) => {
        const merged = new Map<string, AuditSummary>(
          previous.nodes.map((row) => [row.id, row]),
        );
        incoming.nodes.forEach((row) => merged.set(row.id, row));
        const nodes = [...merged.values()].sort(
          (a, b) =>
            b.createdAt.localeCompare(a.createdAt) || b.id.localeCompare(a.id),
        );
        // Refresh newest rows without losing the cursor of older pages already loaded.
        const cursor = after || !olderLoaded.current ? incoming : previous;
        return {
          nodes,
          endCursor: cursor.endCursor,
          hasNextPage: cursor.hasNextPage,
        };
      });
      if (after) olderLoaded.current = true;
      setError("");
      setLoaded(true);
    } catch (e) {
      if (version === epoch.current)
        setError(e instanceof Error ? e.message : "Histórico indisponível.");
    } finally {
      lock.current = false;
      if (version === epoch.current) setBusy(false);
    }
  }
  useEffect(() => {
    const tick = () => {
      if (view.current && !document.hidden) void load();
    };
    tick();
    const timer = setInterval(tick, 3000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [api, account]);
  useEffect(() => {
    if (active && !document.hidden) void load();
  }, [active]);
  return (
    <section
      className="cai-card cai-audit-history"
      aria-label="Histórico de auditorias"
    >
      <h2>Histórico de auditorias</h2>
      {busy && !loaded && <p role="status">Carregando auditorias…</p>}
      {error && (
        <div role="alert" className="cai-warning">
          <p>
            {page.nodes.length
              ? "Os resultados podem estar desatualizados. "
              : ""}
            {error}
          </p>
          <Button disabled={busy} onClick={() => void load()}>
            Tentar novamente
          </Button>
        </div>
      )}
      {loaded && !page.nodes.length && <p>Nenhuma auditoria nesta conta.</p>}
      <ul className="cai-audit-list">
        {page.nodes.map((row) => (
          <li key={row.id}>
            <button
              className="cai-audit-row"
              onClick={() => onOpen(row.id)}
              aria-label={`Abrir auditoria ${row.id}`}
            >
              <span>
                <time dateTime={row.createdAt}>{auditDate(row.createdAt)}</time>
                <span className="cai-audit-meta">
                  {row.productCount}{" "}
                  {row.productCount === 1 ? "produto" : "produtos"} ·{" "}
                    {row.completeAudit ? "Auditoria completa" : row.requestedAnalyses
                    ?.map((k) => analysisLabels[k])
                    .join(", ") || "Catálogo"}
                </span>
                <Status state={row.state} />
              </span>
              <span aria-hidden="true">›</span>
            </button>
          </li>
        ))}
      </ul>
      {page.hasNextPage && (
        <Button disabled={busy} onClick={() => void load(page.endCursor!)}>
          {busy ? "Carregando…" : "Carregar mais"}
        </Button>
      )}
      <CollectionControls api={api} />
    </section>
  );
}

type DetailsProps = {
  api: Transport;
  account: string;
  id: string;
  capabilities: string[];
  onBack: () => void;
};
export function AuditDetails(props: DetailsProps) {
  return <Details key={props.account + ":" + props.id} {...props} />;
}
function Details({
  api,
  account,
  id,
  capabilities,
  onBack,
}: {
  api: Transport;
  account: string;
  id: string;
  capabilities: string[];
  onBack: () => void;
}) {
  const [audit, setAudit] = useState<Audit | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const current = useRef<Audit | null>(null);
  const lock = useRef(false);
  const epoch = useRef(0);
  useEffect(() => {
    epoch.current++;
    return () => {
      epoch.current++;
    };
  }, [api, account, id]);
  async function load() {
    if (lock.current) return;
    lock.current = true;
    const version = epoch.current;
    try {
      const result = await api.request<{ audit: Audit }>(operations.audit, {
        id,
      });
      if (version !== epoch.current) return;
      if (result.audit.account !== account || result.audit.id !== id)
        throw new Error("Auditoria não pertence à conta atual.");
      current.current = result.audit;
      setAudit(result.audit);
      setError("");
    } catch (e) {
      if (version === epoch.current)
        setError(e instanceof Error ? e.message : "Auditoria indisponível.");
    } finally {
      lock.current = false;
      if (version === epoch.current) setLoading(false);
    }
  }
  useEffect(() => {
    const tick = () => {
      if (
        !document.hidden &&
        (!current.current ||
          ["queued", "running"].includes(current.current.state))
      )
        void load();
    };
    tick();
    const timer = setInterval(tick, 3000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [api, account, id]);
  return (
    <section className="cai-card" aria-label="Detalhes da auditoria">
      <Button onClick={onBack}>Voltar</Button>
      <h2>Detalhes da auditoria</h2>
      <p>Conta {account}</p>
      <p className="cai-audit-id">{id}</p>
      {loading && <p role="status">Carregando auditoria…</p>}
      {error && (
        <div role="alert" className="cai-warning">
          <p>
            {audit ? "Os resultados podem estar desatualizados. " : ""}
            {error}
          </p>
          <Button onClick={() => void load()}>Tentar novamente</Button>
        </div>
      )}
      {audit && (
        <>
          <p>
            <time dateTime={audit.createdAt}>{auditDate(audit.createdAt)}</time>{" "}
            ·{" "}
            {audit.results.completeAudit
              ? "Auditoria completa"
              : audit.requestedAnalyses
                  ?.map((k) => analysisLabels[k])
                  .join(", ") || "Catálogo"}{" "}
            · {audit.productCount}{" "}
            {audit.productCount === 1 ? "produto" : "produtos"}
          </p>
          <p>Produtos solicitados: {audit.productIds.join(", ")}</p>
          <label>
            Progresso <progress max={1} value={audit.results.progress || 0} />
          </label>
          <AuditResults api={api} audit={audit} capabilities={capabilities} />
        </>
      )}
    </section>
  );
}
