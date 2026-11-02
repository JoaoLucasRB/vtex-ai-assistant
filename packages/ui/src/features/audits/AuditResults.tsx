import React, { useEffect, useRef, useState } from "react";
import {
  Audit,
  Finding,
  Review,
  Transport,
  operations,
  analysisLabels,
  analysisStatusLabels,
  AnalysisType,
  AnalysisResult,
  ProductResult,
} from "@catalog/graphql-client";
import { Button } from "../../atoms/Button";
import { Status } from "../../atoms/Status";
import { AnalysisMetrics } from "./AnalysisMetrics";

const decisionLabels: Record<string, string> = {
  approved: "Aprovado",
  rejected: "Rejeitado",
  adjusted: "Ajustado",
};
export function AuditResults(props: {
  api: Transport;
  audit: Audit;
  capabilities: string[];
  extraAction?: (finding: Finding) => React.ReactNode;
}) {
  return (
    <Results key={props.audit.account + ":" + props.audit.id} {...props} />
  );
}
function Results({
  api,
  audit,
  capabilities,
  extraAction,
}: {
  api: Transport;
  audit: Audit;
  capabilities: string[];
  extraAction?: (finding: Finding) => React.ReactNode;
}) {
  const [reviews, setReviews] = useState<Record<string, Review>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [adjusted, setAdjusted] = useState("");
  const alive = useRef(true);
  const locked = useRef(false);
  const refs = useRef<Record<string, HTMLElement | null>>({});
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  async function loadReviews() {
    const result = await api.request<{ reviews: Review[] }>(
      operations.reviews,
      { id: audit.id },
    );
    if (alive.current) {
      setReviews(
        Object.fromEntries(result.reviews.map((r) => [r.findingId, r])),
      );
      setLoaded(true);
    }
  }
  useEffect(() => {
    void loadReviews().catch(() => {
      if (alive.current) setError("Não foi possível carregar as revisões.");
    });
  }, [api, audit.id]);
  async function action(work: () => Promise<void>) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      if (alive.current)
        setError(e instanceof Error ? e.message : "Falha na operação.");
    } finally {
      locked.current = false;
      if (alive.current) setBusy(false);
    }
  }
  async function review(finding: Finding, decision: string, value?: string) {
    await api.request(operations.review, {
      audit: audit.id,
      finding: finding.id,
      decision,
      adjusted: value,
    });
    if (!alive.current) return;
    setReviews((current) => ({
      ...current,
      [finding.id]: { findingId: finding.id, decision, adjusted: value },
    }));
    setEditing(null);
    refs.current[finding.id]?.focus();
  }
  async function exportFile(format: string) {
    const result = await api.request<{ exportAudit: string }>(
      operations.export,
      { id: audit.id, format },
    );
    if (!alive.current) return;
    const url = URL.createObjectURL(
      new Blob([result.exportAudit], {
        type: format === "csv" ? "text/csv;charset=utf-8" : "application/json",
      }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "auditoria-" + audit.id + "." + format;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
  const findings = Object.values(audit.results.products || {}).flatMap(
    (p) => p.findings,
  );
  const issueCount = Object.values(audit.results.products || {}).reduce(
    (sum, p) =>
      sum +
      Object.values(p.analyses || {}).reduce(
        (n, a) => n + (a?.issues?.length || 0),
        0,
      ),
    0,
  );
  const findingCount = findings.length + issueCount;
  const reviewing = capabilities.includes("review");
  return (
    <div className="cai-audit-results">
      <div className="cai-toolbar">
        <Status state={audit.state} />
        <span>
          {findingCount} {findingCount === 1 ? "apontamento" : "apontamentos"}
        </span>
        {reviewing && (
          <>
            <Button
              disabled={busy}
              onClick={() => void action(() => exportFile("csv"))}
            >
              Exportar CSV
            </Button>
            <Button
              disabled={busy}
              onClick={() => void action(() => exportFile("json"))}
            >
              JSON
            </Button>
          </>
        )}
      </div>
      {error && (
        <div role="alert" className="cai-error">
          <p>{error}</p>
          {!loaded && (
            <Button disabled={busy} onClick={() => void action(loadReviews)}>
              Tentar novamente
            </Button>
          )}
        </div>
      )}
      {audit.results.errors?.length > 0 && (
        <p className="cai-warning">
          Ocorreram falhas de processamento. Os resultados disponíveis não
          representam aprovação.
        </p>
      )}
      {Object.keys(audit.results.products || {}).length === 0 && (
        <p>Nenhum resultado disponível nas etapas já executadas.</p>
      )}
      {(audit.productIds || [])
        .filter((id) => !audit.results.products?.[id])
        .map((id) => (
          <p key={id} className="cai-warning">
            Produto {id}: sem resultado disponível.
          </p>
        ))}
      {Object.entries(audit.results.products || {}).map(([id, product]) => {
        const missing = Object.entries(product.analyses || {}).filter(
          ([, a]) =>
            a && (!a.data || !["completed", "partial"].includes(a.status)),
        );
        return missing.length ? (
          <aside key={id} className="cai-warning" aria-label="Não analisado">
            <details>
              <summary>
                Produto {id} · Não analisado ({missing.length})
              </summary>
              {missing.map(([kind, a]) => (
                <p key={kind}>
                  {analysisLabels[kind as AnalysisType]} ·{" "}
                  {a ? analysisStatusLabels[a.status] : "Não executada"} ·{" "}
                  {a?.reasonCode || "Aguardando análise"}
                </p>
              ))}
            </details>
          </aside>
        ) : null;
      })}
      {Object.entries(audit.results.products || {})
        .flatMap<{
          id: string;
          product: ProductResult;
          kind: string | null;
          analysis: AnalysisResult | null;
        }>(([id, product]) => {
          if (!product.analyses)
            return [{ id, product, kind: null, analysis: null }];
          return Object.entries(product.analyses)
            .filter(
              ([, a]) => a?.data && ["completed", "partial"].includes(a.status),
            )
            .map(([kind, a]) => ({
              id,
              kind,
              analysis: a!,
              product: {
                ...product,
                findings:
                  a!.data && "findings" in a!.data ? a!.data.findings : [],
                coverage: a!.coverage.limitations,
                partial: a!.status === "partial",
                reason: a!.reasonCode || undefined,
              },
            }));
        })
        .map(({ id, product, kind, analysis }) => (
          <section key={id + ":" + kind} className="cai-product-results">
            <h3>
              Produto {id}
              {typeof product.snapshot?.name === "string"
                ? " · " + product.snapshot.name
                : ""}
            </h3>
            {kind && <h4>{analysisLabels[kind as AnalysisType]}</h4>}
            {analysis?.data && <AnalysisMetrics data={analysis.data} />}
            {analysis?.issues?.map((issue) => (
              <article key={issue.id} className="cai-finding">
                <div className="cai-toolbar">
                  <span className={"cai-severity " + issue.severity}>
                    {issue.severity}
                  </span>
                  <span>{issue.nature.replaceAll("_", " ")}</span>
                </div>
                <h4>{issue.problem}</h4>
                <p className="cai-muted">
                  {issue.rule} · Resultado de consulta, sem aplicação de
                  alterações.
                </p>
                {issue.evidence.map((e, index) => (
                  <blockquote key={index}>
                    <strong>{e.field}</strong>
                    <pre>{e.value}</pre>
                  </blockquote>
                ))}
              </article>
            ))}
            {analysis?.history && (
              <details>
                <summary>
                  Histórico observado · {analysis.history.observedPoints}{" "}
                  observações
                </summary>
                <p>
                  Início:{" "}
                  {new Date(analysis.history.firstObservedAt).toLocaleString(
                    "pt-BR",
                  )}{" "}
                  · Lacunas: {analysis.history.gapCount}
                  {analysis.history.truncated ? " · Amostra limitada" : ""}
                </p>
                {analysis.history.recentSamples.map((sample) => (
                  <div key={sample.observedAt}>
                    <time>
                      {new Date(sample.observedAt).toLocaleString("pt-BR")}
                    </time>
                    <AnalysisMetrics data={sample.data} />
                  </div>
                ))}
              </details>
            )}
            {product.coverage?.length > 0 && (
              <p className="cai-warning">
                {product.coverage.includes("categoria_sem_perfil_aprovado")
                  ? "Regras gerais; categoria sem perfil aprovado. "
                  : "Cobertura: "}
                {product.coverage.join(" · ")}
              </p>
            )}
            {product.partial && (
              <p className="cai-warning">
                Análise parcial: {product.reason || "etapa incompleta"}.
              </p>
            )}
            {!product.findings.length &&
              (!kind || kind.startsWith("catalog_")) && (
                <p>
                  {product.partial
                    ? "Sem apontamentos nas etapas disponíveis; a análise está incompleta."
                    : "Nenhum apontamento nas etapas executadas."}
                </p>
              )}
            {product.findings.map((f) => (
              <article
                key={f.id}
                className="cai-finding"
                tabIndex={-1}
                ref={(el) => {
                  refs.current[f.id] = el;
                }}
              >
                <div className="cai-toolbar">
                  <span className={"cai-severity " + f.severity}>
                    {f.severity}
                  </span>
                  <span>{f.nature.replaceAll("_", " ")}</span>
                  <span>
                    Produto {f.product_id}
                    {f.sku_id ? " · SKU " + f.sku_id : ""}
                  </span>
                </div>
                <h4>{f.problem}</h4>
                <p className="cai-muted">
                  {f.field} · {f.rule}
                </p>
                {f.evidence.map((e, i) => (
                  <blockquote key={i}>
                    <strong>{e.field}</strong>
                    <pre>{e.value || "(vazio)"}</pre>
                  </blockquote>
                ))}
                {f.suggestion ? (
                  <div className="cai-proposal">
                    <strong>Sugestão</strong>
                    <p>{f.suggestion}</p>
                  </div>
                ) : (
                  <p>
                    É necessário {f.action.replaceAll("_", " ")}. Não há valor
                    comprovado para substituir.
                  </p>
                )}
                {reviews[f.id] && (
                  <p role="status">
                    Revisão registrada:{" "}
                    {decisionLabels[reviews[f.id].decision] ||
                      reviews[f.id].decision}
                    {reviews[f.id].adjusted
                      ? " · " + reviews[f.id].adjusted
                      : ""}
                  </p>
                )}
                {reviewing && (
                  <div className="cai-toolbar">
                    <Button
                      disabled={busy || !loaded}
                      onClick={() => void action(() => review(f, "approved"))}
                    >
                      Aprovar
                    </Button>
                    <Button
                      disabled={busy || !loaded}
                      onClick={() => void action(() => review(f, "rejected"))}
                    >
                      Rejeitar
                    </Button>
                    <Button
                      disabled={busy || !loaded}
                      onClick={() => {
                        setEditing(f.id);
                        setAdjusted(
                          reviews[f.id]?.adjusted || f.suggestion || "",
                        );
                      }}
                    >
                      Ajustar
                    </Button>
                    {extraAction?.(f)}
                  </div>
                )}
                {reviewing && editing === f.id && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void action(() => review(f, "adjusted", adjusted));
                    }}
                  >
                    <label>
                      Valor ajustado
                      <textarea
                        autoFocus
                        required
                        value={adjusted}
                        onChange={(e) => setAdjusted(e.target.value)}
                      />
                    </label>
                    <Button disabled={busy || !adjusted.trim()} type="submit">
                      Salvar ajuste
                    </Button>
                    <Button
                      disabled={busy}
                      type="button"
                      onClick={() => {
                        setEditing(null);
                        refs.current[f.id]?.focus();
                      }}
                    >
                      Cancelar ajuste
                    </Button>
                  </form>
                )}
              </article>
            ))}
          </section>
        ))}
      <p className="cai-muted">A revisão não aplica alterações na VTEX.</p>
    </div>
  );
}
