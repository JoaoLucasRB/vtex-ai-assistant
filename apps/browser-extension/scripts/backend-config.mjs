import { fileURLToPath } from "node:url";
import { loadEnv } from "vite";

export const LOCAL_BACKEND = "http://localhost:8000";
export function backendConfig(mode = "production") {
  const root = fileURLToPath(new URL("../../../", import.meta.url));
  const prefixes = ["PUBLIC_URL", "VTEX_BACKEND_URL", "VITE_BACKEND_URL"];
  const rootEnv = loadEnv(mode, root, prefixes);
  const appEnv = loadEnv(
    mode,
    fileURLToPath(new URL("../", import.meta.url)),
    prefixes,
  );
  const env = { ...rootEnv, ...appEnv, ...process.env };
  const value =
    env.VTEX_BACKEND_URL || env.VITE_BACKEND_URL || env.PUBLIC_URL || "";
  let remote = "";
  if (value) {
    let url;
    try {
      url = new URL(value.trim());
    } catch {
      throw new Error("Invalid public backend URL");
    }
    if (
      url.username ||
      url.password ||
      url.search ||
      url.hash ||
      url.pathname !== "/"
    )
      throw new Error(
        "Backend must be an origin without credentials, paths or query strings",
      );
    const loopback = ["localhost", "127.0.0.1"].includes(url.hostname);
    if (url.protocol !== "https:" && !(loopback && url.protocol === "http:"))
      throw new Error("Remote backend must use HTTPS");
    if (url.origin !== LOCAL_BACKEND) remote = url.origin;
  }
  return { local: LOCAL_BACKEND, remote };
}
