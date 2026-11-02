// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { AccountActions } from "./AccountActions";
afterEach(cleanup);
it("opens by keyboard, closes with Escape and restores focus", () => {
  render(
    <AccountActions account="hibrido" disabled={false} onDelete={vi.fn()} />,
  );
  const trigger = screen.getByRole("button", {
    name: "Ações da conta hibrido",
  });
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  const item = screen.getByRole("menuitem", { name: "Apagar conta" });
  expect(document.activeElement).toBe(item);
  fireEvent.keyDown(item, { key: "Escape" });
  expect(screen.queryByRole("menu")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});
it("closes outside and deletes only through the menu item", () => {
  const remove = vi.fn();
  render(<AccountActions account="other" disabled={false} onDelete={remove} />);
  const trigger = screen.getByRole("button");
  fireEvent.click(trigger);
  expect(remove).not.toHaveBeenCalled();
  fireEvent.pointerDown(document.body);
  expect(screen.queryByRole("menu")).toBeNull();
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("menuitem"));
  expect(remove).toHaveBeenCalledOnce();
});
it("closes an open menu when the account becomes busy", () => {
  const view = render(
    <AccountActions account="hibrido" disabled={false} onDelete={vi.fn()} />,
  );
  fireEvent.click(screen.getByRole("button"));
  view.rerender(
    <AccountActions account="hibrido" disabled onDelete={vi.fn()} />,
  );
  expect(screen.queryByRole("menu")).toBeNull();
  expect(screen.getByRole("button").hasAttribute("disabled")).toBe(true);
});
