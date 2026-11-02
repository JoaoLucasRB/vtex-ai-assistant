import type { Session } from "./vendor/graphql-client";

function browserMessage(
  type: string,
  code: string,
  signal: AbortSignal,
): Promise<any> {
  return new Promise((resolve, reject) => {
    const requestId = Math.random().toString(36).slice(2);
    const expected =
      type === "catalog-ai-handoff"
        ? "catalog-ai-handoff-result"
        : "catalog-ai-finish-result";
    const cleanup = () => {
      clearTimeout(timeout);
      clearInterval(retry);
      window.removeEventListener("message", receive);
      signal.removeEventListener("abort", abort);
    };
    const abort = () => {
      cleanup();
      reject(new Error("Conexão cancelada."));
    };
    const receive = (event: MessageEvent) => {
      if (
        event.source !== window ||
        event.origin !== location.origin ||
        event.data?.type !== expected ||
        event.data?.code !== code ||
        event.data?.requestId !== requestId
      )
        return;
      cleanup();
      if (event.data.error)
        reject(new Error("Reinicie a conexão pela extensão."));
      else resolve(event.data.data);
    };
    const timeout = setTimeout(
      () => {
        cleanup();
        reject(new Error("Abra esta conexão pela extensão atualizada."));
      },
      type === "catalog-ai-finish" ? 60000 : 10000,
    );
    const post = () =>
      window.postMessage({ type, code, requestId }, location.origin);
    const retry = setInterval(post, 500);
    window.addEventListener("message", receive);
    signal.addEventListener("abort", abort);
    if (signal.aborted) {
      abort();
      return;
    }
    post();
  });
}

export async function completeExtensionLogin(
  connection: { url: string; session: Session },
  code: string,
  signal: AbortSignal,
) {
  const result = await browserMessage("catalog-ai-handoff", code, signal);
  if (typeof result?.handoff !== "string")
    throw new Error("Tentativa não autorizada.");
  const response = await fetch(connection.url + "/auth/extension/complete", {
    method: "POST",
    signal,
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + connection.session.accessToken,
    },
    body: JSON.stringify({ code, handoff: result.handoff }),
  });
  if (!response.ok)
    throw new Error(
      "Não foi possível conectar. Verifique a conta e reinicie pela extensão.",
    );
  await browserMessage("catalog-ai-finish", code, signal);
  const url = new URL(location.href);
  url.searchParams.delete("extension_code");
  url.searchParams.delete("extension_flow");
  history.replaceState(history.state, "", url.pathname + url.search + url.hash);
}
