// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { Chat } from "./features/chat/Chat";
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("refreshes persisted outcomes without duplicate or empty user messages", async () => {
  vi.spyOn(document, "hidden", "get").mockReturnValue(false);
  let rows: any[] = [
    {
      id: "start",
      message: "/auditar 123",
      answer: "Auditoria iniciada",
      at: "2026-10-31T12:00:00Z",
    },
  ];
  const api = { request: vi.fn(async () => ({ conversations: rows })) as any };
  render(<Chat api={api} compact />);
  await screen.findByText("Auditoria iniciada");
  rows = [
    {
      id: "outcome",
      message: "",
      answer: "Auditoria 123: falhou.",
      at: "2026-10-31T12:01:00Z",
    },
    ...rows,
  ];
  fireEvent(document, new Event("visibilitychange"));
  await screen.findByText("Auditoria 123: falhou.");
  fireEvent(document, new Event("visibilitychange"));
  await waitFor(() => expect(api.request.mock.calls.length).toBe(3));
  expect(screen.getAllByText("Auditoria 123: falhou.")).toHaveLength(1);
  expect(screen.queryByText("Você:", { exact: true })).toBeNull();
});

it("restores outcomes on reopening and clears old messages when the account transport changes", async () => {
  vi.spyOn(document, "hidden", "get").mockReturnValue(false);
  const old = {
    request: vi.fn(async () => ({
      conversations: [{ id: "old", answer: "Auditoria antiga concluída" }],
    })) as any,
  };
  const current = {
    request: vi.fn(async () => ({ conversations: [] })) as any,
  };
  const view = render(<Chat api={old} compact />);
  await screen.findByText("Auditoria antiga concluída");
  view.rerender(<Chat api={current} compact />);
  await waitFor(() =>
    expect(screen.queryByText("Auditoria antiga concluída")).toBeNull(),
  );
});
