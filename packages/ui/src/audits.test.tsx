// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import type { Audit } from "@catalog/graphql-client";
import { AuditHistory, AuditDetails } from "./features/audits/AuditHistory";
import { AuditResults } from "./features/audits/AuditResults";
import { Chat } from "./features/chat/Chat";

const summary = (id: string, day: number, account = "hibrido") => ({
  id,
  account,
  kind: "catalog",
  productCount: 2,
  state: "completed",
  progress: 1,
  createdAt: `2026-10-${day}T12:00:00Z`,
});
const page = (nodes: any[], cursor: string | null = null) => ({
  audits: { nodes, endCursor: cursor, hasNextPage: !!cursor },
});
function audit(): Audit {
  return {
    ...summary("audit", 30),
    kind: "catalog",
    productIds: ["123", "456"],
    cancelRequested: false,
    results: {
      progress: 1,
      errors: [],
      products: {
        "123": {
          snapshot: { name: "Suco" },
          coverage: [],
          partial: false,
          findings: [
            {
              id: "finding",
              product_id: "123",
              field: "description",
              rule: "editorial",
              nature: "melhoria_editorial",
              severity: "baixa",
              problem: "Texto incompleto",
              evidence: [{ field: "description", value: "Suco" }],
              suggestion: "Suco",
              action: "confirmar",
            },
          ],
        },
      },
    },
  };
}
beforeEach(() => {
  vi.spyOn(document, "hidden", "get").mockReturnValue(false);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("renders only analyzed module payloads and accounts separately for denied analyses", async () => {
  const report = audit();
  report.results.schemaVersion = "2";
  report.results.products["123"].findings = [];
  report.results.products["123"].analyses = {
    inventory_availability: {
      status: "partial",
      version: "1",
      data: {
        type: "inventory_availability",
        balances: [
          {
            skuId: "42",
            warehouseId: "A",
            total: 0,
            reserved: 0,
            unlimited: false,
          },
        ],
      },
      reasonCode: null,
      source: "vtex",
      observedAt: "2026-11-01T12:00:00Z",
      coverage: { limitations: ["current_observation_only"] },
    },
    sales_performance: {
      status: "denied",
      version: "1",
      data: null,
      reasonCode: "source_permission_denied",
      source: "vtex",
      observedAt: "2026-11-01T12:00:00Z",
      coverage: { limitations: [] },
    },
  };
  render(
    <AuditResults
      api={{ request: vi.fn(async () => ({ reviews: [] })) as any }}
      audit={report}
      capabilities={["read"]}
    />,
  );
  expect(screen.getByText(/Total 0/)).toBeTruthy();
  expect(
    screen.getByRole("complementary", { name: "Não analisado" }).textContent,
  ).toContain("source_permission_denied");
  expect(screen.queryByRole("heading", { name: "Vendas" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "SEO técnico" })).toBeNull();
  expect(screen.queryByText("Aprovar")).toBeNull();
  await waitFor(() =>
    expect(screen.getByText(/current_observation_only/)).toBeTruthy(),
  );
});

it("shows native-source issues without catalog approval or write controls", async () => {
  const report = audit();
  const source = report.results.products["123"];
  source.findings = [];
  source.analyses = {
    inventory_availability: {
      status: "partial",
      version: "1",
      data: { type: "inventory_availability", balances: [] },
      source: "vtex",
      observedAt: "2026-11-01T12:00:00Z",
      coverage: { limitations: ["current_observation_only"] },
      reasonCode: null,
      issues: [
        {
          id: "stock-issue",
          product_id: "123",
          field: "balances[0]",
          rule: "inventory_availability.no_unreserved_stock",
          severity: "media",
          nature: "possivel_inconsistencia",
          problem: "Sem saldo não reservado neste depósito",
          evidence: [{ field: "balances[0].total", value: "0" }],
          reviewable: false,
        },
      ],
    },
  };
  render(
    <AuditResults
      api={{ request: vi.fn(async () => ({ reviews: [] })) as any }}
      audit={report}
      capabilities={["read", "review", "write"]}
    />,
  );
  await waitFor(() =>
    expect(
      screen.getByRole("heading", {
        name: "Sem saldo não reservado neste depósito",
      }),
    ).toBeTruthy(),
  );
  expect(screen.getByText("1 apontamento")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Aprovar" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Ajustar" })).toBeNull();
});

it("pauses history while inactive or in a hidden document and resumes on return", async () => {
  const request = vi.fn(async () => page([]));
  const props = {
    api: { request: request as any },
    account: "hibrido",
    onOpen: () => {},
  };
  const view = render(<AuditHistory {...props} active={false} />);
  expect(request).not.toHaveBeenCalled();
  vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  view.rerender(<AuditHistory {...props} active />);
  expect(request).not.toHaveBeenCalled();
  vi.spyOn(document, "hidden", "get").mockReturnValue(false);
  fireEvent(document, new Event("visibilitychange"));
  await screen.findByText("Nenhuma auditoria nesta conta.");
  expect(request).toHaveBeenCalledTimes(1);
});

it("retries an initial history failure", async () => {
  const request = vi
    .fn()
    .mockRejectedValueOnce(new Error("Rede indisponível"))
    .mockResolvedValue(page([]));
  render(
    <AuditHistory
      api={{ request }}
      account="hibrido"
      active
      onOpen={() => {}}
    />,
  );
  await screen.findByText("Rede indisponível");
  fireEvent.click(screen.getByRole("button", { name: "Tentar novamente" }));
  await screen.findByText("Nenhuma auditoria nesta conta.");
});

it.each([
  ["Aprovar", "approved", "Aprovado"],
  ["Rejeitar", "rejected", "Rejeitado"],
])(
  "records %s through the structured review operation",
  async (label, decision, status) => {
    const request = vi.fn(async (query: string) =>
      query.includes("Reviews") ? { reviews: [] } : {},
    );
    render(
      <AuditResults
        api={{ request: request as any }}
        audit={audit()}
        capabilities={["review"]}
      />,
    );
    await waitFor(() =>
      expect(
        (screen.getByRole("button", { name: label }) as HTMLButtonElement)
          .disabled,
      ).toBe(false),
    );
    fireEvent.click(screen.getByRole("button", { name: label }));
    await screen.findByText("Revisão registrada: " + status);
    expect(
      (request.mock.calls as any).some((c: any) => c[1]?.decision === decision),
    ).toBe(true);
  },
);

it("shows newest audits first with count, type, status and details navigation", async () => {
  const onOpen = vi.fn();
  const api = {
    request: vi.fn(async () =>
      page([summary("old", 28), summary("new", 30)]),
    ) as any,
  };
  render(<AuditHistory api={api} account="hibrido" active onOpen={onOpen} />);
  await screen.findByRole("button", { name: "Abrir auditoria new" });
  expect(
    screen
      .getAllByRole("button", { name: /Abrir auditoria/ })
      .map((el) => el.getAttribute("aria-label")),
  ).toEqual(["Abrir auditoria new", "Abrir auditoria old"]);
  expect(screen.getAllByText("2 produtos · Catálogo")).toHaveLength(2);
  expect(screen.getAllByText("Concluída")).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", { name: "Abrir auditoria new" }));
  expect(onOpen).toHaveBeenCalledWith("new");
});
it("refreshes without dropping older pages or their next cursor", async () => {
  const request = vi.fn(async (_query, variables) =>
    variables?.after === "older"
      ? page([summary("old", 27)], "oldest")
      : variables?.after === "oldest"
        ? page([summary("last", 26)])
        : page([summary("new", 30)], "older"),
  );
  render(
    <AuditHistory
      api={{ request: request as any }}
      account="hibrido"
      active
      onOpen={() => {}}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Carregar mais" }));
  await screen.findByRole("button", { name: "Abrir auditoria old" });
  fireEvent(document, new Event("visibilitychange"));
  await waitFor(() =>
    expect(request.mock.calls.length).toBeGreaterThanOrEqual(3),
  );
  expect(
    screen.getByRole("button", { name: "Abrir auditoria old" }),
  ).toBeTruthy();
  fireEvent.click(await screen.findByRole("button", { name: "Carregar mais" }));
  await screen.findByRole("button", { name: "Abrir auditoria last" });
  expect(request.mock.calls.some((c) => c[1]?.after === "oldest")).toBe(true);
});
it("preserves loaded rows on refresh errors and retries an empty history", async () => {
  const request = vi.fn(async () => page([summary("new", 30)]));
  render(
    <AuditHistory
      api={{ request: request as any }}
      account="hibrido"
      active
      onOpen={() => {}}
    />,
  );
  await screen.findByRole("button", { name: "Abrir auditoria new" });
  request.mockRejectedValueOnce(new Error("Sessão indisponível"));
  fireEvent(document, new Event("visibilitychange"));
  await screen.findByRole("alert");
  expect(screen.getByText(/desatualizados/)).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "Abrir auditoria new" }),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Tentar novamente" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});
it("shows loading, errors, retry and empty results without overlapping requests", async () => {
  let finish!: (value: any) => void;
  const request = vi.fn(
    () =>
      new Promise((r) => {
        finish = r;
      }),
  );
  render(
    <AuditHistory
      api={{ request: request as any }}
      account="hibrido"
      active
      onOpen={() => {}}
    />,
  );
  fireEvent(document, new Event("visibilitychange"));
  fireEvent(document, new Event("visibilitychange"));
  expect(request).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("status").textContent).toContain("Carregando");
  await act(async () => {
    finish(page([]));
  });
  await screen.findByText("Nenhuma auditoria nesta conta.");
});
it("does not display delayed results from a previous account", async () => {
  let finish!: (value: any) => void;
  const old = {
    request: vi.fn(
      () =>
        new Promise((r) => {
          finish = r;
        }),
    ) as any,
  };
  const current = {
    request: vi.fn(async () =>
      page([summary("new-account", 30, "other")]),
    ) as any,
  };
  const view = render(
    <AuditHistory api={old} account="hibrido" active onOpen={() => {}} />,
  );
  view.rerender(
    <AuditHistory api={current} account="other" active onOpen={() => {}} />,
  );
  await act(async () => {
    finish(page([summary("old-secret", 30)]));
  });
  await screen.findByRole("button", { name: "Abrir auditoria new-account" });
  expect(screen.queryByLabelText("Abrir auditoria old-secret")).toBeNull();
});
it("loads evidence and saved reviews, then saves an inline adjustment and preserves focus", async () => {
  const request = vi.fn(async (query) =>
    query.includes("Reviews")
      ? { reviews: [{ findingId: "finding", decision: "approved" }] }
      : {},
  );
  render(
    <AuditResults
      api={{ request: request as any }}
      audit={audit()}
      capabilities={["read", "review"]}
    />,
  );
  await screen.findByText(/Revisão registrada: Aprovado/);
  fireEvent.click(screen.getByRole("button", { name: "Ajustar" }));
  fireEvent.change(screen.getByLabelText("Valor ajustado"), {
    target: { value: "Suco revisado" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Salvar ajuste" }));
  await screen.findByText(/Revisão registrada: Ajustado/);
  expect(
    (request.mock.calls as any).some(
      (c: any) => c[1]?.adjusted === "Suco revisado",
    ),
  ).toBe(true);
  expect(document.activeElement?.tagName).toBe("ARTICLE");
});
it("shows failed saves and keeps the adjustment available for retry", async () => {
  const request = vi.fn(async (query) => {
    if (query.includes("mutation Review"))
      throw new Error("Permissão revogada");
    return { reviews: [] };
  });
  render(
    <AuditResults
      api={{ request: request as any }}
      audit={audit()}
      capabilities={["review"]}
    />,
  );
  await waitFor(() =>
    expect((screen.getByText("Ajustar") as HTMLButtonElement).disabled).toBe(
      false,
    ),
  );
  fireEvent.click(screen.getByText("Ajustar"));
  fireEvent.click(screen.getByText("Salvar ajuste"));
  await screen.findByText("Permissão revogada");
  expect(screen.getByLabelText("Valor ajustado")).toBeTruthy();
});
it("does not offer review, export or write controls to a reader", async () => {
  render(
    <AuditResults
      api={{ request: vi.fn(async () => ({ reviews: [] })) as any }}
      audit={audit()}
      capabilities={["read", "write"]}
    />,
  );
  await screen.findByText("Texto incompleto");
  expect(screen.queryByText("Aprovar")).toBeNull();
  expect(screen.queryByText("Exportar CSV")).toBeNull();
  expect(screen.queryByText("Prévia de escrita")).toBeNull();
});
it("keeps failed and partial analyses distinct from approval", async () => {
  const report = audit();
  report.state = "failed";
  report.results = { products: {}, errors: [{ type: "timeout" }], progress: 0 };
  render(
    <AuditResults
      api={{ request: vi.fn(async () => ({ reviews: [] })) as any }}
      audit={report}
      capabilities={["read"]}
    />,
  );
  await screen.findByText("Falhou");
  expect(screen.getByText(/não representam aprovação/)).toBeTruthy();
  expect(
    screen.getByText("Produto 456: sem resultado disponível."),
  ).toBeTruthy();
});
it("discards delayed details after another audit is opened", async () => {
  let finish!: (value: any) => void;
  const old = {
    request: vi.fn(
      () =>
        new Promise((r) => {
          finish = r;
        }),
    ) as any,
  };
  const report = audit();
  report.id = "next";
  const current = {
    request: vi.fn(async (query) =>
      query.includes("Reviews") ? { reviews: [] } : { audit: report },
    ) as any,
  };
  const view = render(
    <AuditDetails
      api={old}
      id="old"
      account="hibrido"
      capabilities={[]}
      onBack={() => {}}
    />,
  );
  view.rerender(
    <AuditDetails
      api={current}
      id="next"
      account="hibrido"
      capabilities={[]}
      onBack={() => {}}
    />,
  );
  await act(async () => {
    finish({ audit: { ...audit(), id: "old" } });
  });
  await screen.findByText("next");
  expect(screen.queryByText("old")).toBeNull();
});
it("scrolls compact chat on initial history and own messages but respects reading older messages", async () => {
  let history!: (value: any) => void, answer!: (value: any) => void;
  const request = vi.fn(
    (query: string) =>
      new Promise((resolve) => {
        if (query.includes("History")) history = resolve;
        else answer = resolve;
      }),
  );
  render(<Chat api={{ request: request as any }} compact />);
  const log = screen.getByRole("log");
  Object.defineProperty(log, "scrollHeight", { value: 1000 });
  Object.defineProperty(log, "clientHeight", { value: 100 });
  await act(async () => {
    history({ conversations: [{ message: "olá", answer: "resposta" }] });
  });
  expect(log.scrollTop).toBe(1000);
  fireEvent.change(screen.getByLabelText("Mensagem"), {
    target: { value: "/auditar 123" },
  });
  fireEvent.click(screen.getByText("Enviar"));
  log.scrollTop = 100;
  fireEvent.scroll(log);
  await act(async () => {
    answer({ sendMessage: { answer: "Auditoria iniciada" } });
  });
  expect(log.scrollTop).toBe(100);
  expect(screen.getByLabelText("Mensagem")).toBeTruthy();
});
