// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  act,
} from "@testing-library/react";
import { CollectionControls } from "./features/audits/CollectionControls";
afterEach(cleanup);

it("requires opt-in and saves only explicitly selected product IDs", async () => {
  const request = vi.fn(async (query: string) =>
    query.startsWith("query")
      ? {
          collectionSchedule: {
            enabled: false,
            productIds: [],
            state: "disabled",
          },
        }
      : { configureCollection: { state: "scheduled" } },
  );
  render(<CollectionControls api={{ request: request as any }} />);
  expect(request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Coleta histórica de preços e estoque"));
  await waitFor(() =>
    expect(screen.getByText("Estado da coleta: disabled")).toBeTruthy(),
  );
  fireEvent.change(screen.getByLabelText("Produtos para coleta"), {
    target: { value: "539, 1936" },
  });
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByText("Salvar coleta"));
  await waitFor(() =>
    expect(screen.getByText("Estado da coleta: scheduled")).toBeTruthy(),
  );
  expect((request.mock.calls as unknown[][])[1][1]).toEqual({
    ids: ["539", "1936"],
    enabled: true,
  });
});

it("discards a pending account response after unmount and reports errors", async () => {
  let finish: (value: any) => void = () => {};
  const request = vi.fn(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const view = render(<CollectionControls api={{ request: request as any }} />);
  fireEvent.click(screen.getByText("Coleta histórica de preços e estoque"));
  view.unmount();
  render(
    <CollectionControls
      api={{
        request: vi.fn(async () => {
          throw new Error("network");
        }),
      }}
    />,
  );
  fireEvent.click(screen.getByText("Coleta histórica de preços e estoque"));
  await act(async () => {
    finish({
      collectionSchedule: {
        enabled: true,
        productIds: ["private-old-product"],
        state: "scheduled",
      },
    });
  });
  expect(screen.queryByDisplayValue("private-old-product")).toBeNull();
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain(
      "Não foi possível carregar",
    ),
  );
});
