// @vitest-environment jsdom
import React from "react";
import { afterEach, it, expect, vi } from "vitest";
import {
  render,
  screen,
  fireEvent,
  waitFor,
  cleanup,
} from "@testing-library/react";
import { Chat } from "./features/chat/Chat";
afterEach(cleanup);
it("sends natural language with a UUID and preserves it across a network retry", async () => {
  let attempts = 0;
  const mutations: any[] = [];
  const api = {
    request: vi.fn(async (query: string, variables: any) => {
      if (!query.startsWith("mutation")) return { conversations: [] };
      mutations.push(variables);
      if (++attempts === 1) throw new Error("Temporary network error");
      return {
        sendMessage: {
          id: "turn",
          message: variables.message,
          answer: "Audit started: own-job",
          state: "completed",
        },
      };
    }) as any,
  };
  render(<Chat api={api} compact />);
  fireEvent.change(screen.getByLabelText("Mensagem"), {
    target: { value: "Could you audit product 539?" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Tentar novamente" }),
  );
  await screen.findByText("Audit started: own-job");
  expect(mutations).toHaveLength(2);
  expect(mutations[0].clientMessageId).toMatch(/^[0-9a-f]{8}-[0-9a-f-]{27}$/);
  expect(mutations[1].clientMessageId).toBe(mutations[0].clientMessageId);
  expect(mutations[0].message).toBe("Could you audit product 539?");
  expect(screen.queryByRole("button", { name: "Tentar novamente" })).toBeNull();
});
it("discards a delayed natural-language response after changing identity", async () => {
  let resolve!: (value: any) => void;
  const first = {
    request: vi.fn((query: string) =>
      query.startsWith("mutation")
        ? new Promise((r) => {
            resolve = r;
          })
        : Promise.resolve({ conversations: [] }),
    ) as any,
  };
  const second = { request: vi.fn(async () => ({ conversations: [] })) as any };
  const view = render(<Chat api={first} compact />);
  fireEvent.change(screen.getByLabelText("Mensagem"), {
    target: { value: "Audit product 539" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
  await waitFor(() => expect(resolve).toBeDefined());
  view.rerender(<Chat api={second} compact />);
  resolve({ sendMessage: { id: "old", answer: "Old private audit answer" } });
  await waitFor(() => expect(second.request).toHaveBeenCalled());
  expect(screen.queryByText("Old private audit answer")).toBeNull();
  expect(screen.queryByText("Você: Audit product 539")).toBeNull();
});

it("merges a persisted pending turn with its local message and resumes with the same UUID", async () => {
  vi.spyOn(document, "hidden", "get").mockReturnValue(false);
  let stored: any[] = [];
  let clientId = "";
  let attempts = 0;
  const api = {
    request: vi.fn(async (query: string, variables: any) => {
      if (!query.startsWith("mutation")) return { conversations: stored };
      clientId = variables.clientMessageId;
      if (++attempts === 1) {
        stored = [
          {
            id: "server-turn",
            clientMessageId: clientId,
            message: variables.message,
            answer: "",
            state: "processing",
            retryAfter: new Date(Date.now() - 1000).toISOString(),
          },
        ];
        throw new Error("Network lost");
      }
      expect(variables.clientMessageId).toBe(clientId);
      stored = [
        {
          id: "server-turn",
          clientMessageId: clientId,
          message: variables.message,
          answer: "Audit started: one-job",
          state: "completed",
        },
      ];
      return { sendMessage: stored[0] };
    }) as any,
  };
  render(<Chat api={api} compact />);
  fireEvent.change(screen.getByLabelText("Mensagem"), {
    target: { value: "Audit product 539" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
  await screen.findByText("Network lost");
  fireEvent(document, new Event("visibilitychange"));
  await screen.findByRole("button", { name: "Retomar solicitação" });
  expect(screen.getAllByText("Você: Audit product 539")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Retomar solicitação" }));
  await screen.findByText("Audit started: one-job");
  expect(screen.getAllByText("Você: Audit product 539")).toHaveLength(1);
});
