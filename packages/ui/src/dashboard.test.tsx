// @vitest-environment jsdom
import React from "react";
import {
  render,
  screen,
  fireEvent,
  waitFor,
  cleanup,
} from "@testing-library/react";
import { afterEach, describe, it, expect, vi } from "vitest";
import { Dashboard } from "./index";
afterEach(cleanup);
describe("dashboard", () => {
  it("fixes Admin account and starts audit with product IDs", async () => {
    const request = vi.fn(async (query: string) =>
      query.includes("mutation StartAudit")
        ? {
            startAudit: {
              id: "job",
              state: "queued",
              results: { products: {}, progress: 0 },
            },
          }
        : { audits: { nodes: [], hasNextPage: false } },
    );
    render(
      <Dashboard
        api={{ request: request as any }}
        account="hibrido"
        capabilities={["read", "audit"]}
      />,
    );
    expect(
      screen.getByRole("combobox", { name: "Tipo de análise" }),
    ).toBeTruthy();
    fireEvent.change(
      screen.getByRole("combobox", { name: "Tipo de análise" }),
      { target: { value: "catalog_quality" } },
    );
    fireEvent.change(screen.getByPlaceholderText("123, 456, 789"), {
      target: { value: "12, 34" },
    });
    fireEvent.click(screen.getByText("Iniciar análise"));
    await waitFor(() =>
      expect(
        request.mock.calls.some((c) => c[0].includes("mutation StartAudit")),
      ).toBe(true),
    );
  });
  it("does not enable audit for a reader", () => {
    const request = vi.fn(async () => ({
      audits: { nodes: [], hasNextPage: false },
    }));
    render(
      <Dashboard
        api={{ request: request as any }}
        account="hibrido"
        capabilities={["read"]}
      />,
    );
    expect(
      (screen.getByText("Iniciar análise") as HTMLButtonElement).disabled,
    ).toBe(true);
  });
});

// Account remounts must also protect against responses from an old connection.
it("discards delayed audit responses after an account switch", async () => {
  let finish: (value: any) => void = () => {};
  const old = {
    request: vi.fn(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    ) as any,
  };
  const current = {
    request: vi.fn(async () => ({
      audits: { nodes: [], hasNextPage: false },
    })) as any,
  };
  const { rerender } = render(
    <Dashboard api={old} account="old" capabilities={["read"]} />,
  );
  rerender(<Dashboard api={current} account="new" capabilities={["read"]} />);
  finish({
    audits: {
      nodes: [
        { id: "old-secret-job", state: "completed", results: { progress: 1 } },
      ],
      hasNextPage: false,
    },
  });
  await waitFor(() => expect(screen.getByText("new")).toBeTruthy());
  expect(screen.queryByText("old-secr")).toBeNull();
});
it("shows transport errors without presenting a clean audit", async () => {
  const request = vi.fn(async () => {
    throw new Error("Sessão expirada");
  });
  render(
    <Dashboard
      api={{ request: request as any }}
      account="hibrido"
      capabilities={["read"]}
    />,
  );
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain("Sessão expirada"),
  );
  expect(screen.queryByText("Concluída")).toBeNull();
});

it("remounts private Admin history when the user changes within the same account", async () => {
  let finish!: (value: any) => void;
  const old = {
    request: vi.fn(
      () =>
        new Promise((r) => {
          finish = r;
        }),
    ),
  };
  const current = {
    request: vi.fn(async () => ({ audits: { nodes: [], hasNextPage: false } })),
  };
  const view = render(
    <Dashboard
      api={old as any}
      account="hibrido"
      userId="alice"
      capabilities={["read", "audit"]}
    />,
  );
  view.rerender(
    <Dashboard
      api={current as any}
      account="hibrido"
      userId="bob"
      capabilities={["read", "audit"]}
    />,
  );
  finish({
    audits: {
      nodes: [
        {
          id: "alice-private-audit",
          state: "completed",
          results: { progress: 1, products: {} },
        },
      ],
      hasNextPage: false,
    },
  });
  await waitFor(() => expect(current.request).toHaveBeenCalled());
  expect(screen.queryByText(/alice-private/)).toBeNull();
});
