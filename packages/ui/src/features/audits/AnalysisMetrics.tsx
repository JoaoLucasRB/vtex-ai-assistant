import React from "react";
import { AnalysisData } from "@catalog/graphql-client";

const value = (n: number | null) => (n === null ? "Não informado" : String(n));
const amount = (n: number, decimals: number | null) =>
  decimals === null
    ? n + " (unidades menores)"
    : (n / Math.pow(10, decimals)).toFixed(decimals);
export function AnalysisMetrics({ data }: { data: AnalysisData }) {
  switch (data.type) {
    case "catalog_quality":
    case "catalog_seo":
      return <p>{data.checksExecuted} grupos de verificações executados.</p>;
    case "sales_performance":
      return (
        <div>
          <p>
            {data.since} — {data.until} · {data.timezone}
          </p>
          <p>
            {data.ordersScanned} pedidos examinados. Receita de mercadorias
            faturadas, sem frete e impostos.
          </p>
          {data.buckets.length === 0 ? (
            <p>Nenhuma venda observada no conjunto examinado.</p>
          ) : (
            data.buckets.map((b, i) => (
              <p key={i}>
                {b.currency} · Canal {b.channel} · Seller {b.seller}: {b.units}{" "}
                unidades · Receita {amount(b.revenueMinor, b.currencyDecimals)}{" "}
                · Canceladas {b.cancelledUnits} · Período anterior:{" "}
                {b.previousUnits} unidades,{" "}
                {amount(b.previousRevenueMinor, b.currencyDecimals)}
              </p>
            ))
          )}
        </div>
      );
    case "pricing_promotions":
    case "profitability": {
      const prices =
        data.type === "profitability" ? data.components : data.prices;
      return (
        <div>
          {data.type === "profitability" && (
            <p>
              Componentes disponíveis; margem de contribuição completa não
              calculada.
            </p>
          )}
          {prices.map((p) => (
            <p key={p.skuId}>
              SKU {p.skuId} · Canal {p.channel} · Base: {value(p.basePrice)} ·
              Lista: {value(p.listPrice)} · Efetivo: {value(p.effectivePrice)} ·
              Custo configurado: {value(p.costPrice)} · Moeda:{" "}
              {p.currency || "não informada"}
            </p>
          ))}
        </div>
      );
    }
    case "inventory_availability":
      return (
        <div>
          {data.balances.length === 0 && <p>Nenhum saldo retornado.</p>}
          {data.balances.map((b, i) => (
            <p key={i}>
              SKU {b.skuId} · Depósito {b.warehouseId} · Total {b.total} ·
              Reservado {b.reserved}
              {b.unlimited ? " · Estoque ilimitado" : ""}
              {b.unlimited === null ? " · Limite de estoque não informado" : ""}
            </p>
          ))}
        </div>
      );
    case "product_page":
      return (
        <dl>
          <dt>HTTP</dt>
          <dd>{data.httpStatus}</dd>
          <dt>Título</dt>
          <dd>{data.title || "Ausente"}</dd>
          <dt>Nome no HTML</dt>
          <dd>{data.productNamePresent ? "Sim" : "Não"}</dd>
          <dt>Viewport declarado</dt>
          <dd>{data.viewportDeclared ? "Sim" : "Não"}</dd>
          <dt>Inspeção no navegador</dt>
          <dd>{data.rendered ? "Executada em 375 px" : "Não executada"}</dd>
          {data.rendered && (
            <>
              <dt>Rolagem horizontal</dt>
              <dd>
                {data.mobileHorizontalOverflow ? "Detectada" : "Não detectada"}
              </dd>
              <dt>Controles de variação</dt>
              <dd>{data.variationControls}</dd>
              <dt>Links verificados</dt>
              <dd>
                {data.linksChecked} · Falhas HTTP: {data.brokenLinks}
              </dd>
            </>
          )}
        </dl>
      );
    case "technical_seo":
      return (
        <dl>
          <dt>HTTP</dt>
          <dd>{data.httpStatus}</dd>
          <dt>Canonical</dt>
          <dd>{data.canonical || "Ausente"}</dd>
          <dt>Robots</dt>
          <dd>{data.robots || "Não declarado"}</dd>
          <dt>Dados estruturados</dt>
          <dd>{data.structuredDataBlocks} blocos</dd>
          <dt>Título</dt>
          <dd>{data.title || "Ausente"}</dd>
          <dt>Meta description</dt>
          <dd>{data.metaDescription || "Ausente"}</dd>
        </dl>
      );
    case "images_media":
      return (
        <div>
          {!data.images.length && <p>Nenhuma imagem retornada.</p>}
          {data.images.map((img, i) => (
            <p key={i}>
              Imagem {i + 1} · HTTP {img.httpStatus ?? "não verificado"} ·{" "}
              {img.width ?? "?"} × {img.height ?? "?"}
              {img.duplicateOf ? " · Duplicada" : ""}
            </p>
          ))}
          {data.visualChecks?.map((check, i) => (
            <p key={"visual-" + i}>
              Possível problema visual · Imagem {check.imageIndex + 1}:{" "}
              {check.issue}
            </p>
          ))}
        </div>
      );
    case "delivery_eligibility":
      return (
        <div>
          <p>
            Canal {data.channel} · Seller {data.seller}
          </p>
          {data.options.map((o, i) => (
            <p key={i}>
              SKU {o.skuId} · {o.available ? "Disponível" : "Indisponível"} ·{" "}
              {o.service} ·{" "}
              {o.priceMinor === null
                ? "Preço não informado"
                : o.priceMinor + " (unidades menores)"}{" "}
              · {o.estimate || "Sem prazo"}
            </p>
          ))}
        </div>
      );
    case "customer_feedback":
      return (
        <p>
          {data.reviewsObserved} avaliações observadas · Média{" "}
          {value(data.averageRating)}
        </p>
      );
    default:
      return null;
  }
}
