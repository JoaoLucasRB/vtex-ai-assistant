import React from "react";

export function Notification({
  kind,
  title,
  children,
  onClose,
}: {
  kind: "success" | "warning" | "error";
  title: string;
  children?: React.ReactNode;
  onClose: () => void;
}) {
  return (
    <div className={`cai-notification cai-notification--${kind}`}>
      <span className="cai-notification-icon" aria-hidden="true">
        <span />
      </span>
      <div
        className="cai-notification-copy"
        role={kind === "success" ? "status" : "alert"}
      >
        <strong>{title}</strong>
        {children && <p>{children}</p>}
      </div>
      <button
        type="button"
        className="cai-notification-close"
        aria-label={`Fechar notificação: ${title}`}
        onClick={onClose}
      >
        ×
      </button>
    </div>
  );
}
