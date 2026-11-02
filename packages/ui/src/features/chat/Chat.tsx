import React, { useEffect, useRef, useState } from "react";
import { Transport, operations } from "@catalog/graphql-client";
import { Button } from "../../atoms/Button";
function messageUuid() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, (value) =>
    value.toString(16).padStart(2, "0"),
  ).join("");
  return (
    hex.slice(0, 8) +
    "-" +
    hex.slice(8, 12) +
    "-" +
    hex.slice(12, 16) +
    "-" +
    hex.slice(16, 20) +
    "-" +
    hex.slice(20)
  );
}
export function Chat({
  api,
  compact = false,
  active: visible = true,
}: {
  api: Transport;
  compact?: boolean;
  active?: boolean;
}) {
  const [text, setText] = useState("");
  type Entry = {
    id?: string;
    message?: string;
    answer?: string;
    at?: string;
    state?: string;
    clientMessageId?: string;
    retryable?: boolean;
    retryAfter?: string;
  };
  const [messages, setMessages] = useState<Entry[]>([]);
  const sending = useRef(false);
  const counter = useRef(0);
  const visibleRef = useRef(visible);
  visibleRef.current = visible;
  function key(entry: Entry) {
    return (
      entry.clientMessageId ||
      entry.id ||
      JSON.stringify([entry.at, entry.message, entry.answer])
    );
  }
  function merge(current: Entry[], incoming: Entry[]) {
    const values = new Map(current.map((entry) => [key(entry), entry]));
    incoming.forEach((entry) => {
      const previous = values.get(key(entry));
      if (
        previous &&
        (previous.state === "completed" || previous.state === "failed") &&
        (entry.state === "processing" || entry.state === "pending")
      )
        return;
      values.set(key(entry), entry);
    });
    return [...values.values()].sort(
      (a, b) => (Date.parse(a.at || "") || 0) - (Date.parse(b.at || "") || 0),
    );
  }
  const [busy, setBusy] = useState(false);
  const log = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const alive = useRef(true);
  const epoch = useRef(0);
  useEffect(() => {
    epoch.current++;
    setMessages([]);
    following.current = true;
    sending.current = false;
    setBusy(false);
    return () => {
      epoch.current++;
    };
  }, [api]);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    if (compact && following.current && log.current)
      log.current.scrollTop = log.current.scrollHeight;
  }, [messages, compact]);
  useEffect(() => {
    let active = true,
      loading = false;
    async function tick() {
      if (
        !active ||
        loading ||
        sending.current ||
        document.hidden ||
        !visibleRef.current
      )
        return;
      loading = true;
      try {
        const result = await api.request<{ conversations: Entry[] }>(
          operations.history,
        );
        if (active && !sending.current && Array.isArray(result.conversations))
          setMessages((current) =>
            merge(current, result.conversations.slice().reverse()),
          );
      } catch {
        /* Keep the loaded conversation during temporary connection failures. */
      } finally {
        loading = false;
      }
    }
    void tick();
    const timer = setInterval(() => void tick(), 3000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      active = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [api, visible]);
  async function submit(retry?: Entry) {
    if (sending.current) return;
    sending.current = true;
    const message = retry?.message || text.trim();
    if (!message) {
      sending.current = false;
      return;
    }
    const clientMessageId = retry?.clientMessageId || messageUuid();
    const localId = retry?.id || "local:" + ++counter.current;
    const version = epoch.current;
    const at = new Date().toISOString();
    following.current = true;
    if (!retry) setText("");
    setBusy(true);
    setMessages((current) => [
      ...current.filter((entry) => entry.id !== localId),
      { id: localId, message, at, clientMessageId },
    ]);
    try {
      const result = await api.request<{
        sendMessage: Entry;
      }>(operations.chat, { message, clientMessageId });
      if (alive.current && version === epoch.current)
        setMessages((current) =>
          merge(
            current.filter((entry) => entry.id !== localId),
            [
              {
                message,
                at,
                clientMessageId,
                ...result.sendMessage,
                id: result.sendMessage.id || localId,
              },
            ],
          ),
        );
    } catch (e) {
      if (alive.current && version === epoch.current)
        setMessages((current) =>
          current.map((entry) =>
            entry.id === localId
              ? {
                  ...entry,
                  retryable: true,
                  answer: e instanceof Error ? e.message : "Falha no envio",
                }
              : entry,
          ),
        );
    } finally {
      if (version === epoch.current) {
        sending.current = false;
        if (alive.current) setBusy(false);
      }
    }
  }
  return (
    <section
      className={"cai-card" + (compact ? " cai-chat--compact" : "")}
      aria-label="Chat do catálogo"
    >
      <h2>Assistente de catálogo</h2>
      <p className="cai-muted">
        {compact
          ? "Peça uma análise ou tire dúvidas sobre seus resultados. Ex.: analise o produto 539."
          : "Converse sobre seus produtos e auditorias. Atalhos: /auditar ID, /audit ID e /status ID."}
      </p>
      <div
        ref={log}
        className="cai-chat-messages"
        role="log"
        aria-live="polite"
        tabIndex={compact ? 0 : undefined}
        onScroll={() => {
          if (log.current)
            following.current =
              log.current.scrollHeight -
                log.current.scrollTop -
                log.current.clientHeight <
              32;
        }}
      >
        {messages.map((entry) => (
          <React.Fragment key={key(entry)}>
            {entry.message && (
              <p className="cai-message">Você: {entry.message}</p>
            )}
            {entry.answer && <p className="cai-message">{entry.answer}</p>}
            {entry.state === "processing" && !entry.answer && (
              <p className="cai-message">Processando sua solicitação…</p>
            )}
            {(entry.retryable ||
              (entry.state === "processing" &&
                entry.clientMessageId &&
                entry.retryAfter &&
                Date.parse(entry.retryAfter) <= Date.now())) && (
              <Button
                type="button"
                disabled={busy}
                onClick={() => void submit(entry)}
              >
                {entry.retryable ? "Tentar novamente" : "Retomar solicitação"}
              </Button>
            )}
          </React.Fragment>
        ))}
      </div>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <label>
          Mensagem
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Ex.: pode analisar o produto 539?"
            maxLength={2000}
            required
          />
        </label>
        <Button disabled={busy || !text.trim()}>
          {busy ? "Enviando…" : "Enviar"}
        </Button>
      </form>
    </section>
  );
}
