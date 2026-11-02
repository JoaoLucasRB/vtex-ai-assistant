const env = (import.meta as ImportMeta & { env?: Record<string, string> }).env;
declare const __VTEX_PUBLIC_BACKEND_URL__: string;
export const LOCAL_BACKEND_URL = "http://localhost:8000";
export const PUBLIC_BACKEND_URL =
  typeof __VTEX_PUBLIC_BACKEND_URL__ === "undefined"
    ? ""
    : __VTEX_PUBLIC_BACKEND_URL__;
export const BACKEND_URL = new URL(
  env?.VITE_BACKEND_URL || "http://localhost:8000",
).origin;
export const WORKSPACE = env?.VITE_VTEX_WORKSPACE ?? "catalogaidev";
export async function resolveBackendUrl(
  publicUrl = PUBLIC_BACKEND_URL,
): Promise<string> {
  if (!publicUrl || publicUrl === LOCAL_BACKEND_URL) return LOCAL_BACKEND_URL;
  try {
    const response = await fetch(LOCAL_BACKEND_URL + "/ready", {
      signal: AbortSignal.timeout(2000),
      redirect: "error",
      credentials: "omit",
      cache: "no-store",
    });
    if (response.ok && (await response.json()).status === "ready")
      return LOCAL_BACKEND_URL;
  } catch {
    /* Local backend unavailable on this computer. */
  }
  return publicUrl;
}
export function adminLoginUrl(account: string) {
  return `https://${account}.myvtex.com/admin`;
}
export function adminUrl(account: string) {
  return `https://${WORKSPACE ? WORKSPACE + "--" : ""}${account}.myvtex.com/admin/app/catalog-ai`;
}
