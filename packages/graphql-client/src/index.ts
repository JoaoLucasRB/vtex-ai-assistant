import { ApolloClient, InMemoryCache, HttpLink, gql } from "@apollo/client";
import type { AnalysisResult, AnalysisType } from "./analyses";
export * from "./analyses";
export interface Session {
  account: string;
  userId: string;
  accessToken: string;
  refreshToken: string;
  expiresAt: string;
  capabilities: string[];
}
export interface DiagnosticEvent {
  id: string;
  created_at: string;
  tenant_id?: string;
  audit_id?: string;
  product_id?: string;
  request_id?: string;
  correlation_id?: string;
  process: "api" | "worker" | "maintenance" | "cli";
  event: string;
  original_event?: string;
  stage: string;
  outcome: "success" | "failure" | "partial" | "cancelled" | "retry" | "queued";
  severity: "info" | "warning" | "error";
  error_code?: string;
  duration_ms?: number;
  attempt?: number;
  provider?: "vtex" | "groq";
  operation?: string;
  http_status?: number;
  provider_request_id?: string;
  model?: string;
  prompt_version?: string;
  tokens?: number;
  rejected_count?: number;
}
export interface DiagnosticEventsPage {
  nodes: DiagnosticEvent[];
  endCursor: string | null;
  hasNextPage: boolean;
}
export interface Evidence {
  field: string;
  value: string;
}
export interface ConversationEntry {
  id: string;
  message?: string;
  answer?: string;
  at?: string;
  state?: "pending" | "processing" | "completed" | "failed";
  auditId?: string;
  type?: string;
  clientMessageId?: string;
  retryAfter?: string;
}
export interface Finding {
  id: string;
  product_id: string;
  sku_id?: string;
  field: string;
  rule: string;
  nature: string;
  severity: string;
  problem: string;
  evidence: Evidence[];
  suggestion?: string;
  action: string;
}
export interface ProductResult {
  analyses?: Partial<Record<AnalysisType, AnalysisResult>>;
  snapshot: Record<string, unknown>;
  findings: Finding[];
  coverage: string[];
  partial: boolean;
  reason?: string;
}
export interface Audit {
  requestedAnalyses?: AnalysisType[];
  id: string;
  account: string;
  state: string;
  cancelRequested: boolean;
  createdAt: string;
  productIds: string[];
  productCount: number;
  kind: "catalog";
  results: {
    schemaVersion?: string;
    requestedAnalyses?: AnalysisType[];
    completeAudit?: boolean;
    products: Record<string, ProductResult>;
    errors: unknown[];
    progress: number;
  };
}
export interface AuditSummary {
  completeAudit?: boolean;
  requestedAnalyses?: AnalysisType[];
  id: string;
  account: string;
  createdAt: string;
  productCount: number;
  kind: "catalog";
  state: string;
  progress: number;
}
export interface AuditHistoryPage {
  nodes: AuditSummary[];
  endCursor: string | null;
  hasNextPage: boolean;
}
export interface Review {
  findingId: string;
  decision: string;
  adjusted?: string;
}
export interface Page {
  nodes: Audit[];
  endCursor: string | null;
  hasNextPage: boolean;
}
export interface Transport {
  request<T>(query: string, variables?: Record<string, unknown>): Promise<T>;
}
export function createClient(
  url: string,
  getSession: () => Promise<Session>,
): Transport {
  const client = new ApolloClient({
    cache: new InMemoryCache(),
    link: new HttpLink({
      uri: url + "/graphql",
      fetch: async (input, init) => {
        const session = await getSession();
        return fetch(input, {
          ...init,
          headers: {
            ...init?.headers,
            Authorization: "Bearer " + session.accessToken,
          },
        });
      },
    }),
  });
  return {
    async request<T>(query: string, variables?: Record<string, unknown>) {
      const doc = gql(query);
      const result = query.trim().startsWith("mutation")
        ? await client.mutate({ mutation: doc, variables })
        : await client.query({
            query: doc,
            variables,
            fetchPolicy: "no-cache",
          });
      return result.data as T;
    },
  };
}
export const operations = {
  history: "query History{conversations}",
  settings:
    "mutation Settings($settings:JSON!){saveSettings(settings:$settings)}",
  audits: "query Audits($after:String){audits(after:$after)}",
  auditHistory:
    "query AuditHistory($after:String){audits(after:$after,first:20,summaryOnly:true)}",
  reviews: "query Reviews($id:String!){reviews(auditId:$id)}",
  audit: "query Audit($id:String!){audit(id:$id)}",
  start:
    "mutation StartAudit($ids:[String!]!,$key:String!,$analyses:[String!],$parameters:JSON){startAudit(productIds:$ids,idempotencyKey:$key,analyses:$analyses,parameters:$parameters)}",
  cancel: "mutation Cancel($id:String!){cancelAudit(id:$id)}",
  review:
    "mutation Review($audit:String!,$finding:String!,$decision:String!,$adjusted:String){review(auditId:$audit,findingId:$finding,decision:$decision,adjusted:$adjusted)}",
  export:
    "mutation Export($id:String!,$format:String!){exportAudit(id:$id,format:$format)}",
  chat: "mutation Chat($message:String!,$clientMessageId:String){sendMessage(message:$message,clientMessageId:$clientMessageId)}",
  config: "query Configuration{configuration}",
  categories: "query Categories{categories}",
  profile: "mutation Profile($profile:JSON!){saveProfile(profile:$profile)}",
  preview:
    "mutation Preview($audit:String!,$finding:String!){previewWrite(auditId:$audit,findingId:$finding)}",
  apply:
    "mutation Apply($id:String!,$value:String!){applyWrite(id:$id,confirmedValue:$value)}",
};
