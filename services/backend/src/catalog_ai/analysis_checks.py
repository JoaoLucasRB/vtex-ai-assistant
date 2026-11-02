"""Versioned deterministic checks on verified typed source data; never catalog write proposals."""

import hashlib
import json

from catalog_ai.analyses import AnalysisResult


def inspect(kind: str, product_id: str, section: dict) -> dict:
    data = section.get("data")
    if not data:
        return section
    issues = []

    def add(code, problem, field, value, severity="baixa", nature="possivel_inconsistencia"):
        evidence = [
            {"field": field, "value": json.dumps(value, ensure_ascii=False, sort_keys=True)}
        ]
        identifier = hashlib.sha256(
            json.dumps([kind, product_id, code, evidence], sort_keys=True).encode()
        ).hexdigest()[:24]
        issues.append(
            {
                "id": identifier,
                "rule": kind + "." + code,
                "version": "1",
                "product_id": product_id,
                "field": field,
                "nature": nature,
                "severity": severity,
                "problem": problem,
                "evidence": evidence,
                "reviewable": False,
            }
        )

    if kind == "sales_performance":
        for index, bucket in enumerate(data["buckets"]):
            if bucket["previousUnits"] > bucket["units"]:
                add(
                    "observed_units_decline",
                    "Menos unidades observadas que no período anterior; considere a cobertura da amostra.",
                    f"buckets[{index}]",
                    bucket,
                )
    elif kind == "pricing_promotions":
        for index, price in enumerate(data["prices"]):
            if any(
                price.get(field) is not None and price[field] < 0
                for field in ("basePrice", "listPrice", "costPrice", "effectivePrice")
            ):
                add(
                    "negative_price",
                    "A fonte retornou um valor de preço negativo.",
                    f"prices[{index}]",
                    price,
                    "alta",
                    "erro_confirmado",
                )
            if (
                price.get("listPrice")
                and price.get("effectivePrice") is not None
                and price["effectivePrice"] > price["listPrice"]
            ):
                add(
                    "effective_above_list",
                    "Preço efetivo acima do preço de lista neste contexto.",
                    f"prices[{index}]",
                    price,
                )
    elif kind == "inventory_availability":
        for index, balance in enumerate(data["balances"]):
            if balance["unlimited"] is False and balance["total"] - balance["reserved"] <= 0:
                add(
                    "no_unreserved_stock",
                    "Sem saldo não reservado neste depósito; isso não prova indisponibilidade em todos os canais.",
                    f"balances[{index}]",
                    balance,
                    "media",
                )
            if balance["unlimited"] is False and balance["reserved"] > balance["total"]:
                add(
                    "reserved_above_total",
                    "Quantidade reservada acima da quantidade total informada.",
                    f"balances[{index}]",
                    balance,
                    "media",
                )
    elif kind in ("product_page", "technical_seo"):
        if data["httpStatus"] >= 400:
            add(
                "http_failure",
                "A página consultada retornou falha HTTP.",
                "httpStatus",
                data["httpStatus"],
                "alta",
                "erro_confirmado",
            )
        if kind == "product_page" and data.get("rendered") and data.get("mobileHorizontalOverflow"):
            add(
                "mobile_overflow",
                "Rolagem horizontal detectada na largura de 375 px.",
                "mobileHorizontalOverflow",
                True,
            )
        if kind == "technical_seo":
            if not data.get("canonical"):
                add(
                    "canonical_not_observed",
                    "Canonical não observado no HTML consultado.",
                    "canonical",
                    None,
                )
            if "noindex" in (data.get("robots") or "").lower():
                add(
                    "noindex_observed",
                    "Diretiva noindex observada; confirme se ela é intencional.",
                    "robots",
                    data["robots"],
                )
            if not data["structuredDataBlocks"]:
                add(
                    "json_ld_not_observed",
                    "Nenhum bloco JSON-LD observado no HTML consultado.",
                    "structuredDataBlocks",
                    0,
                )
    elif kind == "images_media":
        if not data["images"]:
            add(
                "no_published_images_observed",
                "A consulta pública não retornou imagens para este produto.",
                "images",
                [],
            )
        for index, image in enumerate(data["images"]):
            if image.get("httpStatus") is not None and image["httpStatus"] >= 400:
                add(
                    "asset_http_failure",
                    "A imagem consultada retornou falha HTTP.",
                    f"images[{index}]",
                    image,
                    "media",
                    "erro_confirmado",
                )
            if image.get("duplicateOf"):
                add(
                    "identical_image_bytes",
                    "Imagens com bytes idênticos; confirme se a repetição é intencional.",
                    f"images[{index}]",
                    image,
                )
        labels = {
            "blur": "Possível desfoque",
            "cropped_product": "Possível produto cortado",
            "text_overlay": "Possível texto sobreposto",
            "possible_product_mismatch": "Possível divergência visual com o nome do produto",
        }
        for check in data.get("visualChecks", []):
            add(
                "visual_" + check["issue"],
                labels[check["issue"]] + "; requer confirmação humana.",
                "visualChecks",
                check,
            )
    elif kind == "delivery_eligibility":
        for index, option in enumerate(data["options"]):
            if not option["available"]:
                add(
                    "unavailable_in_context",
                    "A simulação não retornou disponibilidade nesta combinação de destino, canal e seller.",
                    f"options[{index}]",
                    option,
                    "media",
                )
    elif (
        kind == "customer_feedback"
        and data["reviewsObserved"] >= 5
        and data["averageRating"] is not None
        and data["averageRating"] < 3
    ):
        add(
            "rating_below_three",
            "Média observada abaixo de três estrelas; isso não identifica a causa das avaliações.",
            "averageRating",
            data["averageRating"],
        )
    return AnalysisResult.model_validate(
        {**section, "issues": issues, "rulesVersion": "1"}
    ).model_dump(mode="json")
