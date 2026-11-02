import type {RecorderState, ParamsContext} from "@vtex/api/lib/service/worker/runtime/typings";
import { createHmac, randomBytes } from "crypto";
import { IOClients, JanusClient, ExternalClient, IOContext, Service, method } from "@vtex/api";

class Identity extends JanusClient {
  async user(token: string) {
    return this.http.post<{
      authStatus: string; id: string; account: string; audience: string; tokenType: string;
    }>(
      "/api/vtexid/credential/validate",
      { token },
      { headers: { "x-vtex-use-https": "true" } },
    );
  }
}
class Bridge extends ExternalClient {
  constructor(context: IOContext, url: string) {super(url.replace(/^https:/,'http:'), context,{timeout:20000,retries:0,headers:{'x-vtex-use-https':'true'}});}
  exchange(body:string,signature:string){return this.http.post('/auth/bridge',body,{headers:{'Content-Type':'application/json','x-bridge-signature':signature}});}
}
class Clients extends IOClients {
  get identity() {
    return this.getOrSet("identity", Identity);
  }
}
export default new Service<
  Clients,
  RecorderState,
  ParamsContext
>({
  clients: { implementation: Clients, options:{default:{retries:0,timeout:20000}} },
  routes: {
    session: method({
      POST: async (ctx) => {
        const origin = ctx.get("origin");
        let originMatches = false;
        try {
          originMatches = !!origin && new URL(origin).host === ctx.host;
        } catch { /* Reject malformed origins without returning request contents. */ }
        ctx.set("Cache-Control", "no-store");
        if (!originMatches) {
          ctx.status = 403;
          ctx.body = { code: "SESSION_ORIGIN_REJECTED", error: "Origem da solicitação não autorizada" };
          return;
        }
        const token = ctx.vtex.adminUserAuthToken;
        if (!token) {
          ctx.status = 401;
          ctx.body = { code: "VTEX_ADMIN_TOKEN_MISSING", error: "Entre novamente no VTEX Admin" };
          return;
        }
        let config;
        try {
          config = await ctx.clients.apps.getAppSettings(process.env.VTEX_APP_ID!);
        } catch {
          ctx.status = 502;
          ctx.body = { code: "VTEX_APP_SETTINGS_FAILED", error: "Não foi possível ler a configuração privada do app" };
          return;
        }
        if (
          !config.backendUrl?.startsWith("https://") ||
          !config.bridgeSecret ||
          config.bridgeSecret.length < 32
        ) {
          ctx.status = 503;
          ctx.body = { code: "BRIDGE_NOT_CONFIGURED", error: "Ponte não configurada" };
          return;
        }
        let identity;
        try {
          identity = await ctx.clients.identity.user(token);
        } catch {
          ctx.status = 502;
          ctx.body = { code: "VTEX_IDENTITY_LOOKUP_FAILED", error: "Não foi possível verificar a identidade no VTEX" };
          return;
        }
        if (!identity || identity.authStatus !== "Success" || !identity.id ||
            identity.account !== ctx.vtex.account || identity.audience !== "admin" ||
            identity.tokenType !== "user") {
          ctx.status = 401;
          ctx.body = { code: "VTEX_IDENTITY_MISSING", error: "Identidade administrativa não confirmada" };
          return;
        }
        const body = JSON.stringify({
          account: ctx.vtex.account,
          user: identity.id,
          token,
          timestamp: Math.floor(Date.now() / 1000),
          nonce: randomBytes(24).toString("hex"),
          audience: "catalog-ai",
        });
        const signature = createHmac("sha256", config.bridgeSecret)
          .update(body)
          .digest("hex");
        try {
          const session = await new Bridge(ctx.vtex,config.backendUrl).exchange(body,signature);
          ctx.set("Cache-Control", "no-store");
          ctx.body = { url: config.backendUrl, session };
        } catch {
          ctx.status = 502;
          ctx.body = { code: "BACKEND_SESSION_FAILED", error: "Falha ao verificar identidade no backend" };
        }
      },
    }),
  },
});
