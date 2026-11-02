import React, { useEffect, useRef, useState } from "react";
import { Transport } from "@catalog/graphql-client";
import { Button } from "../../atoms/Button";

export function CollectionControls({ api }: { api: Transport }) {
  const [open, setOpen] = useState(false);
  const [ids, setIds] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [state, setState] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const epoch = useRef(0);
  const locked = useRef(false);
  useEffect(
    () => () => {
      epoch.current++;
    },
    [api],
  );
  async function toggle() {
    setOpen((v) => !v);
    if (open || locked.current) return;
    const version = epoch.current;
    locked.current = true;
    setBusy(true);
    try {
      const result = await api.request<{
        collectionSchedule: {
          enabled: boolean;
          productIds: string[];
          state: string;
        };
      }>("query CollectionSchedule { collectionSchedule }");
      if (version !== epoch.current) return;
      setEnabled(result.collectionSchedule.enabled);
      setIds(result.collectionSchedule.productIds.join(", "));
      setState(result.collectionSchedule.state);
    } catch {
      if (version === epoch.current)
        setError("Não foi possível carregar a coleta.");
    } finally {
      locked.current = false;
      if (version === epoch.current) setBusy(false);
    }
  }
  async function save() {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError("");
    const version = epoch.current;
    try {
      const result = await api.request<{
        configureCollection: { state: string };
      }>(
        "mutation ConfigureCollection($ids:[String!]!,$enabled:Boolean!){configureCollection(productIds:$ids,enabled:$enabled)}",
        { ids: ids.split(/[ ,;]+/).filter(Boolean), enabled },
      );
      if (version === epoch.current) setState(result.configureCollection.state);
    } catch {
      if (version === epoch.current)
        setError("Não foi possível salvar a coleta.");
    } finally {
      locked.current = false;
      if (version === epoch.current) setBusy(false);
    }
  }
  return (
    <div className="cai-collection">
      <Button aria-expanded={open} onClick={() => void toggle()}>
        Coleta histórica de preços e estoque
      </Button>
      {open && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <p>
            Coleta a cada seis horas enquanto o computador e os serviços
            estiverem ativos. A sessão expirada pausa a coleta; períodos sem
            observação ficam indicados no histórico.
          </p>
          <label>
            Produtos para coleta
            <input
              required
              value={ids}
              onChange={(e) => setIds(e.target.value)}
              placeholder="539, 1936"
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />{" "}
            Ativar coleta para estes produtos
          </label>
          <Button type="submit" disabled={busy}>
            Salvar coleta
          </Button>
          {state && <p role="status">Estado da coleta: {state}</p>}
          {error && <p role="alert">{error}</p>}
        </form>
      )}
    </div>
  );
}
