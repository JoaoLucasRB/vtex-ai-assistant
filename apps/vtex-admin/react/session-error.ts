/** Render only our bounded diagnostic code; never render upstream bodies or secrets. */
export function sessionError(status: number, payload: unknown): string {
  const code = payload && typeof payload === "object"
    ? (payload as { code?: unknown }).code : undefined;
  const suffix = typeof code === "string" && /^[A-Z_]{3,64}$/.test(code)
    ? " · " + code : "";
  return "Não foi possível validar a sessão VTEX (HTTP " + status + suffix + ").";
}
