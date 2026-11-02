declare module "vtex.render-runtime" {
  export function useRuntime(): { account: string; workspace: string };
}

// The browser supports these APIs; VTEX's TypeScript 3.9 DOM/lib definitions predate them.
interface Crypto {
  randomUUID(): string;
}
interface String {
  replaceAll(search: string, replacement: string): string;
}
