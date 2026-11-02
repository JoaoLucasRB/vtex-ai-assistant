// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { Panel } from "./AccountsPanel";

let snapshot: any;
let messages: any[];
let custom: ((message: any) => Promise<any>) | undefined;
vi.mock("@catalog/ui", () => ({
  Button: (props: any) => <button {...props} />,
  Chat: () => <div>Chat da conta</div>,
  AuditHistory: () => <div>Histórico da conta</div>,
  AuditDetails: () => <div>Detalhes da conta</div>,
}));
beforeEach(() => {
  snapshot = {
    accounts: [
      { account: "hibrido", connected: true, userId: "user" },
      { account: "other", connected: false, userId: "user" },
    ],
    lastAccount: "hibrido",
    pending: null,
  };
  messages = [];
  custom = undefined;
  vi.stubGlobal("chrome", {
    runtime: {
      sendMessage: vi.fn(async (message) => {
        messages.push(message);
        if (custom) {
          const value = await custom(message);
          if (value) return value;
        }
        if (message.type === "state")
          return { data: structuredClone(snapshot) };
        if (message.type === "connect")
          snapshot.pending = {
            account: message.account,
            expires: Date.now() + 600000,
          };
        if (message.type === "cancel") snapshot.pending = null;
        return { data: { userId: "user" } };
      }),
    },
    permissions: { request: vi.fn(async () => true) },
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
describe("extension accounts navigation", () => {
  it("shows branded empty state and accessible inline help with focus return", async () => {
    snapshot.accounts = [];
    render(<Panel />);
    await screen.findByText("Nenhuma conta salva.");
    expect(screen.getByAltText("SMOLLAN").getAttribute("src")).toBe(
      "/smollan-logo.svg",
    );
    expect(screen.getByText("Conecte uma conta para começar")).toBeTruthy();
    const help = screen.getByRole("button", { name: "Ajuda" });
    fireEvent.click(help);
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Fechar ajuda" }),
    );
    fireEvent.keyDown(
      screen.getByRole("region", { name: "Ajuda da extensão" }),
      { key: "Escape" },
    );
    expect(
      screen.queryByRole("region", { name: "Ajuda da extensão" }),
    ).toBeNull();
    expect(document.activeElement).toBe(help);
  });
  it("replaces the empty invitation with the pending account connection", async () => {
    snapshot.accounts = [];
    snapshot.pending = { account: "another", expires: Date.now() + 600000 };
    render(<Panel />);
    await screen.findByText("Aguardando login no Admin de another…");
    expect(screen.queryByText("Nenhuma conta salva.")).toBeNull();
    expect(
      screen
        .getByRole("button", { name: "Adicionar conta" })
        .hasAttribute("disabled"),
    ).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    await screen.findByText("Nenhuma conta salva.");
  });
  it("shows saved count and login status without card footer messages", async () => {
    render(<Panel />);
    await screen.findByRole("button", { name: "hibrido — Conectado" });
    expect(
      screen.getByRole("heading", { name: "Suas contas 02" }),
    ).toBeTruthy();
    expect(screen.queryByText("Continuar com esta conta")).toBeNull();
    expect(screen.queryByText("Clique para reconectar")).toBeNull();
    expect(
      screen.getByRole("button", { name: "other — Desconectado" }),
    ).toBeTruthy();
  });
  it("requests only cookies and the entered account host, and handles permission denial", async () => {
    vi.mocked(chrome.permissions.request).mockImplementation(async () => false);
    render(<Panel />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Adicionar conta" }),
    );
    fireEvent.change(screen.getByLabelText("Conta"), {
      target: { value: "another" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Conectar pelo Admin" }),
    );
    await screen.findByRole("alert");
    expect(chrome.permissions.request).toHaveBeenCalledWith({
      permissions: ["cookies"],
      origins: ["https://another.myvtex.com/*"],
    });
    expect(messages.some((m) => m.type === "connect")).toBe(false);
  });
  it("deletes a row without opening the account and refreshes the list", async () => {
    custom = async (message) => {
      if (message.type === "delete-account")
        snapshot.accounts = snapshot.accounts.filter(
          (a: any) => a.account !== message.account,
        );
    };
    render(<Panel />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Ações da conta hibrido" }),
    );
    fireEvent.click(screen.getByRole("menuitem", { name: "Apagar conta" }));
    await screen.findByText("Conta apagada");
    expect(
      screen.queryByRole("button", { name: "hibrido — Conectado" }),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "other — Desconectado" }),
    ).toBeTruthy();
    expect(messages.some((m) => m.type === "select")).toBe(false);
  });
  it("returns to accounts after deleting the active account", async () => {
    custom = async (message) => {
      if (message.type === "delete-account")
        snapshot.accounts = snapshot.accounts.filter(
          (a: any) => a.account !== message.account,
        );
    };
    render(<Panel />);
    fireEvent.click(
      await screen.findByRole("button", { name: "hibrido — Conectado" }),
    );
    await screen.findByRole("button", { name: "Trocar Conta" });
    await waitFor(() =>
      expect(
        (
          screen.getByRole("button", {
            name: "Apagar conta hibrido",
          }) as HTMLButtonElement
        ).disabled,
      ).toBe(false),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Apagar conta hibrido" }),
    );
    await screen.findByText("Conta apagada");
    expect(screen.queryByText("Chat da conta")).toBeNull();
    expect(
      screen.getByRole("button", { name: "Adicionar conta" }),
    ).toBeTruthy();
  });
  it("resumes a pending login when reopened and offers cancellation", async () => {
    snapshot.pending = { account: "hibrido", expires: Date.now() + 600000 };
    render(<Panel />);
    await screen.findByText("Aguardando login no Admin de hibrido…");
    await waitFor(() =>
      expect(messages.some((m) => m.type === "exchange")).toBe(true),
    );
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    await waitFor(() =>
      expect(screen.queryByLabelText("Conexão em andamento")).toBeNull(),
    );
    expect(messages.some((m) => m.type === "cancel")).toBe(true);
  });
  it("discards delayed page context after returning to accounts", async () => {
    let resolve!: (value: any) => void;
    custom = async (message) =>
      message.type === "page-context"
        ? new Promise((r) => {
            resolve = r;
          })
        : undefined;
    render(<Panel />);
    fireEvent.click(
      await screen.findByRole("button", { name: "hibrido — Conectado" }),
    );
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Usar esta página como contexto",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Trocar Conta" }));
    resolve({ data: { title: "conteúdo exclusivo da conta antiga" } });
    await screen.findByRole("button", { name: "Adicionar conta" });
    await waitFor(() =>
      expect(
        (
          screen.getByRole("button", {
            name: "Atualizar lista",
          }) as HTMLButtonElement
        ).disabled,
      ).toBe(false),
    );
    expect(screen.queryByText(/conteúdo exclusivo/)).toBeNull();
  });
  it("keeps the header and opens an accessible disclosure without a backend field", async () => {
    render(<Panel />);
    await screen.findByRole("button", { name: "hibrido — Conectado" });
    expect(
      screen.getByRole("heading", { name: "Mais clareza para sua operação." }),
    ).toBeTruthy();
    expect(screen.queryByLabelText("URL do backend")).toBeNull();
    const add = screen.getByRole("button", { name: "Adicionar conta" });
    expect(add.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(add);
    expect(add.getAttribute("aria-expanded")).toBe("true");
    expect((screen.getByLabelText("Conta") as HTMLInputElement).value).toBe(
      "hibrido",
    );
    fireEvent.click(add);
    expect(
      screen
        .getByLabelText("Conta")
        .closest(".cai-disclosure")
        ?.hasAttribute("inert"),
    ).toBe(true);
    await waitFor(() => expect(screen.queryByLabelText("Conta")).toBeNull());
  });
  it("opens only the agent and returns to the list without logging out", async () => {
    render(<Panel />);
    fireEvent.click(
      await screen.findByRole("button", { name: "hibrido — Conectado" }),
    );
    await screen.findByRole("button", { name: "Trocar Conta" });
    expect(
      screen.queryByRole("button", { name: "Adicionar conta" }),
    ).toBeNull();
    expect(screen.getByText("Chat da conta")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Trocar Conta" }));
    await screen.findByRole("button", { name: "Adicionar conta" });
    expect(screen.queryByText("Chat da conta")).toBeNull();
    expect(messages.some((m) => m.type === "logout")).toBe(false);
  });
  it("reconnects a disconnected account and stays on the list after automatic success", async () => {
    custom = async (message) => {
      if (message.type === "exchange") {
        snapshot.pending = null;
        snapshot.accounts[1].connected = true;
        return { data: { notice: "Conta reconectada" } };
      }
    };
    render(<Panel />);
    fireEvent.click(
      await screen.findByRole("button", { name: "other — Desconectado" }),
    );
    await screen.findByText("Conta reconectada");
    expect(messages.find((m) => m.type === "connect").account).toBe("other");
    expect(screen.queryByText("Chat da conta")).toBeNull();
    await screen.findByRole("button", { name: "other — Conectado" });
  });
  it("shows an empty state and handles validation errors without opening the agent", async () => {
    snapshot.accounts = [];
    const view = render(<Panel />);
    await screen.findByText(/Nenhuma conta salva/);
    view.unmount();
    snapshot.accounts = [
      { account: "hibrido", connected: true, userId: "user" },
    ];
    custom = async (message) =>
      message.type === "select"
        ? { error: "Reconecte esta conta no Admin." }
        : undefined;
    render(<Panel />);
    fireEvent.click(
      await screen.findByRole("button", { name: "hibrido — Conectado" }),
    );
    await screen.findByRole("alert");
    expect(screen.queryByText("Chat da conta")).toBeNull();
  });
  it("disables refresh while waiting and displays network warnings", async () => {
    let resolve!: (value: any) => void;
    render(<Panel />);
    await screen.findByRole("button", { name: "hibrido — Conectado" });
    custom = async (message) =>
      message.type === "state"
        ? new Promise((r) => {
            resolve = r;
          })
        : undefined;
    fireEvent.click(screen.getByRole("button", { name: "Atualizar lista" }));
    expect(
      (
        screen.getByRole("button", {
          name: "Atualizar lista",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
    resolve({ data: { ...snapshot, warning: "Atualização indisponível" } });
    await screen.findByText("Atualização indisponível");
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Atualizar lista" }),
      ).toBeTruthy(),
    );
  });
});

it("clears the active chat immediately when the same account changes identity", async () => {
  let listener!: (message: any) => void;
  (chrome.runtime as any).onMessage = {
    addListener: vi.fn((fn) => {
      listener = fn;
    }),
    removeListener: vi.fn(),
  };
  render(<Panel />);
  fireEvent.click(
    await screen.findByRole("button", { name: "hibrido — Conectado" }),
  );
  await screen.findByText("Chat da conta");
  snapshot.accounts[0].userId = "second-user";
  const { act } = await import("@testing-library/react");
  act(() =>
    listener({ type: "connection-identity-changed", account: "hibrido" }),
  );
  expect(screen.queryByText("Chat da conta")).toBeNull();
  expect(screen.queryByText("Histórico da conta")).toBeNull();
  await screen.findByRole("button", { name: "Adicionar conta" });
});
