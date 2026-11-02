import React, { useEffect, useRef, useState } from "react";

export function AccountActions({
  account,
  disabled,
  onDelete,
}: {
  account: string;
  disabled: boolean;
  onDelete: () => void;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const item = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    item.current?.focus();
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);
  return (
    <div
      ref={root}
      className="cai-account-actions"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node))
          setOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          setOpen(false);
          trigger.current?.focus();
        }
        if (
          open &&
          ["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)
        ) {
          event.preventDefault();
          item.current?.focus();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="cai-account-actions-trigger"
        disabled={disabled}
        aria-label={`Ações da conta ${account}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setOpen(true);
          }
        }}
      >
        <img
          src="/account-actions.svg"
          alt=""
          aria-hidden="true"
          width="18"
          height="18"
        />
      </button>
      {open && (
        <div
          role="menu"
          aria-label={`Ações da conta ${account}`}
          className="cai-account-menu"
        >
          <button
            ref={item}
            type="button"
            role="menuitem"
            disabled={disabled}
            onClick={() => {
              setOpen(false);
              onDelete();
            }}
          >
            Apagar conta
          </button>
        </div>
      )}
    </div>
  );
}
