import { readFile, writeFile } from "node:fs/promises";
import { backendConfig } from "./backend-config.mjs";
const config = backendConfig();
const manifest = JSON.parse(await readFile("manifest.json", "utf8"));
manifest.host_permissions = [
  ...new Set([
    ...manifest.host_permissions,
    config.local + "/*",
    ...(config.remote ? [config.remote + "/*"] : []),
  ]),
];
await writeFile("dist/manifest.json", JSON.stringify(manifest, null, 2) + "\n");
