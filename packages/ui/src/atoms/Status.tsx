import React from "react";
export function Status({ state }: { state: string }) {
  const labels: Record<string, string> = {
    queued: "Na fila",
    running: "Em análise",
    completed: "Concluída",
    partial: "Parcial",
    failed: "Falhou",
    cancelled: "Cancelada",
  };
  return (
    <span className={"cai-status " + state}>{labels[state] || state}</span>
  );
}
