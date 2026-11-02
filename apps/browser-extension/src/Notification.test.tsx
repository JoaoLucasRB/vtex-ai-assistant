// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Notification } from "./Notification";

afterEach(cleanup);
it.each(["success", "warning", "error"] as const)(
  "renders accessible %s notification and closes on request",
  (kind) => {
    const close = vi.fn();
    const view = render(
      <Notification kind={kind} title="Aviso" onClose={close}>
        Detalhes da operação
      </Notification>,
    );
    expect(
      screen.getByRole(kind === "success" ? "status" : "alert").textContent,
    ).toContain("Detalhes da operação");
    expect(
      view.container.querySelector(`.cai-notification--${kind}`),
    ).toBeTruthy();
    expect(
      view.container
        .querySelector(".cai-notification-icon")
        ?.getAttribute("aria-hidden"),
    ).toBe("true");
    fireEvent.click(
      screen.getByRole("button", { name: "Fechar notificação: Aviso" }),
    );
    expect(close).toHaveBeenCalledOnce();
  },
);
