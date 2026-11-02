import type { Finding } from "./index";

export const analysisLabels = {
  catalog_quality: "Qualidade do cadastro",
  catalog_seo: "SEO do cadastro",
  sales_performance: "Vendas",
  conversion_funnel: "Conversão",
  pricing_promotions: "Preços e promoções",
  inventory_availability: "Estoque e disponibilidade",
  product_page: "Página do produto",
  images_media: "Imagens e mídia",
  technical_seo: "SEO técnico",
  delivery_eligibility: "Entrega",
  customer_feedback: "Avaliações",
  profitability: "Rentabilidade",
};
export type AnalysisType = keyof typeof analysisLabels;
export const analysisStatusLabels = {
  queued: "Na fila",
  running: "Em andamento",
  completed: "Concluída",
  partial: "Parcial",
  failed: "Falhou",
  unavailable: "Indisponível",
  denied: "Acesso negado",
  skipped: "Não executada",
};
export type Price = {
  skuId: string;
  basePrice: number | null;
  listPrice: number | null;
  costPrice: number | null;
  effectivePrice: number | null;
  currency: string | null;
  channel: string;
};
export type AnalysisData =
  | {
      type: "catalog_quality" | "catalog_seo";
      checksExecuted: number;
      findings: Finding[];
    }
  | {
      type: "sales_performance";
      since: string;
      until: string;
      previousSince: string;
      timezone: string;
      ordersScanned: number;
      buckets: {
        currency: string;
        currencyDecimals: number | null;
        channel: string;
        seller: string;
        units: number;
        revenueMinor: number;
        cancelledUnits: number;
        previousUnits: number;
        previousRevenueMinor: number;
      }[];
    }
  | { type: "pricing_promotions"; prices: Price[] }
  | {
      type: "inventory_availability";
      balances: {
        skuId: string;
        warehouseId: string;
        total: number;
        reserved: number;
        unlimited: boolean | null;
      }[];
    }
  | {
      type: "product_page";
      url: string;
      httpStatus: number;
      title: string | null;
      productNamePresent: boolean;
      viewportDeclared: boolean;
      rendered?: boolean;
      mobileHorizontalOverflow?: boolean | null;
      variationControls?: number | null;
      linksChecked?: number;
      brokenLinks?: number;
    }
  | {
      type: "technical_seo";
      url: string;
      httpStatus: number;
      canonical: string | null;
      robots: string | null;
      structuredDataBlocks: number;
      title: string | null;
      metaDescription: string | null;
    }
  | {
      type: "images_media";
      images: {
        url: string;
        httpStatus: number | null;
        width: number | null;
        height: number | null;
        duplicateOf: string | null;
      }[];
      visualChecks?: { imageIndex: number; issue: string }[];
    }
  | {
      type: "delivery_eligibility";
      channel: string;
      seller: string;
      options: {
        skuId: string;
        available: boolean;
        service: string;
        priceMinor: number | null;
        estimate: string | null;
      }[];
    }
  | {
      type: "customer_feedback";
      reviewsObserved: number;
      averageRating: number | null;
      distribution: Record<string, number>;
    }
  | {
      type: "profitability";
      components: Price[];
      completeContributionAvailable: false;
    }
  | { type: "conversion_funnel"; sourceAvailable: false };
export interface AnalysisResult {
  issues?: (Omit<Finding, "action"> & { reviewable: false })[];
  history?: {
    firstObservedAt: string;
    lastObservedAt: string;
    observedPoints: number;
    gapCount: number;
    truncated: boolean;
    recentSamples: { observedAt: string; data: AnalysisData }[];
  } | null;
  status:
    | "queued"
    | "running"
    | "completed"
    | "partial"
    | "failed"
    | "unavailable"
    | "denied"
    | "skipped";
  version: string;
  data: AnalysisData | null;
  reasonCode: string | null;
  source: string;
  observedAt: string | null;
  coverage: { limitations: string[] };
}
