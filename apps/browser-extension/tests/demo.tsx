import React, { useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { Dashboard } from "@catalog/ui";
import {
  analysisLabels,
  type AnalysisType,
  type AnalysisResult,
  type Audit,
  type Transport,
} from "@catalog/graphql-client";
import "@catalog/ui/src/styles.css";
const finding = {
  id: "finding",
  product_id: "123",
  field: "description",
  rule: "consistency.volume",
  nature: "possivel_inconsistencia",
  severity: "alta",
  problem: "Volume divergente",
  evidence: [
    { field: "name", value: "Suco 500 ml" },
    { field: "description", value: "Embalagem de 300 ml" },
  ],
  action: "confirmar",
};
function Demo() {
  const [account, setAccount] = useState("hibrido");
  const api = useMemo<Transport>(() => {
    let job: Audit | null = null;
    return {
      async request<T>(query, variables) {
        await new Promise((r) => setTimeout(r, 40));
        let data: unknown = {};
        if (query.includes("startAudit")) {
          job = {
            id: "job-" + account,
            account,
            state: "completed",
            createdAt: new Date().toISOString(),
            cancelRequested: false,
            productIds: ["123"],
            productCount: 1,
            kind: "catalog",
            results: {
              progress: 1,
              errors: [],
              products: {
                "123": {
                  snapshot: { name: "Suco 500 ml" },
                  findings: [finding],
                  coverage: [],
                  partial: false,
                },
              },
            },
          };
          const requested = variables?.analyses as string[] | undefined;
          if (requested?.length) {
            const kinds =
              requested[0] === "complete"
                ? (Object.keys(analysisLabels) as AnalysisType[])
                : (requested as AnalysisType[]);
            job.requestedAnalyses = kinds;
            job.results.schemaVersion = "2";
            job.results.completeAudit = requested[0] === "complete";
            const sections: Partial<Record<AnalysisType, AnalysisResult>> = {};
            for (const kind of kinds) {
              const data =
                kind === "catalog_quality"
                  ? { type: kind, checksExecuted: 4, findings: [finding] }
                  : kind === "inventory_availability"
                    ? {
                        type: kind,
                        balances: [
                          {
                            skuId: "42",
                            warehouseId: "A",
                            total: 0,
                            reserved: 0,
                            unlimited: false,
                          },
                        ],
                      }
                    : null;
              sections[kind] = {
                status: data ? "completed" : "denied",
                version: "1",
                source: "vtex",
                observedAt: new Date().toISOString(),
                coverage: { limitations: [] },
                reasonCode: data ? null : "source_permission_denied",
                data,
              };
            }
            job.results.products["123"].analyses = sections;
            job.results.products["123"].findings = kinds.includes(
              "catalog_quality",
            )
              ? [finding]
              : [];
            job.state = Object.values(sections).every(
              (s) => s?.status === "completed",
            )
              ? "completed"
              : "partial";
          }
          data = { startAudit: job };
        } else if (query.includes("audits"))
          data = {
            audits: {
              nodes: job ? [job] : [],
              hasNextPage: false,
              endCursor: null,
            },
          };
        else if (query.includes("audit(")) data = { audit: job };
        else if (query.includes("reviews(")) data = { reviews: [] };
        else if (query.includes("review("))
          data = { review: { decision: variables?.decision } };
        else if (query.includes("exportAudit"))
          data = { exportAudit: "produto,campo\n123,description" };
        else if (query.includes("sendMessage"))
          data = {
            sendMessage: { answer: "Solicitação recebida para " + account },
          };
        return data as T;
      },
    };
  }, [account]);
  return (
    <>
      <label>
        Simular conta do ambiente de testes
        <select
          aria-label="Conta do teste"
          value={account}
          onChange={(e) => setAccount(e.target.value)}
        >
          <option>hibrido</option>
          <option>outra-conta</option>
        </select>
      </label>
      <Dashboard
        api={api}
        account={account}
        capabilities={["read", "audit", "review"]}
      />
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Demo />);
