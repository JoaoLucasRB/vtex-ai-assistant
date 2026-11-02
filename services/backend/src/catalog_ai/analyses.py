"""Versioned, validated analysis contracts. No model-controlled tools or metrics."""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from catalog_ai.domain import Evidence, Finding

AnalysisType = Literal[
    "catalog_quality",
    "catalog_seo",
    "sales_performance",
    "conversion_funnel",
    "pricing_promotions",
    "inventory_availability",
    "product_page",
    "images_media",
    "technical_seo",
    "delivery_eligibility",
    "customer_feedback",
    "profitability",
]
TYPES: tuple[AnalysisType, ...] = (
    "catalog_quality",
    "catalog_seo",
    "sales_performance",
    "conversion_funnel",
    "pricing_promotions",
    "inventory_availability",
    "product_page",
    "images_media",
    "technical_seo",
    "delivery_eligibility",
    "customer_feedback",
    "profitability",
)
Status = Literal[
    "queued", "running", "completed", "partial", "failed", "unavailable", "denied", "skipped"
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Parameters(Strict):
    postalCode: str | None = Field(default=None, pattern=r"^\d{8}$")
    country: Literal["BRA"] = "BRA"
    channel: str = Field(default="1", pattern=r"^\d{1,8}$")
    seller: str = Field(default="1", pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    quantity: int = Field(default=1, ge=1, le=100)


class IdentifiedFinding(Finding):
    id: str


class CatalogData(Strict):
    type: Literal["catalog_quality", "catalog_seo"]
    checksExecuted: int = Field(ge=0)
    findings: list[IdentifiedFinding] = Field(default_factory=list)


class SalesBucket(Strict):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    currencyDecimals: int | None = Field(default=None, ge=0, le=4)
    channel: str = Field(max_length=30)
    seller: str = Field(max_length=100)
    units: int
    revenueMinor: int
    cancelledUnits: int
    previousUnits: int
    previousRevenueMinor: int


class SalesData(Strict):
    type: Literal["sales_performance"] = "sales_performance"
    since: str
    until: str
    previousSince: str
    timezone: str
    ordersScanned: int
    buckets: list[SalesBucket]


class Price(Strict):
    skuId: str
    basePrice: float | None = None
    listPrice: float | None = None
    costPrice: float | None = None
    effectivePrice: float | None = None
    currency: str | None = None
    channel: str


class PricingData(Strict):
    type: Literal["pricing_promotions"] = "pricing_promotions"
    prices: list[Price]


class Balance(Strict):
    skuId: str
    warehouseId: str = Field(max_length=100)
    total: int
    reserved: int
    unlimited: bool | None


class InventoryData(Strict):
    type: Literal["inventory_availability"] = "inventory_availability"
    balances: list[Balance]


class PageData(Strict):
    type: Literal["product_page"] = "product_page"
    url: str
    httpStatus: int
    title: str | None
    productNamePresent: bool
    viewportDeclared: bool
    rendered: bool = False
    mobileHorizontalOverflow: bool | None = None
    variationControls: int | None = None
    linksChecked: int = 0
    brokenLinks: int = 0


class SEOData(Strict):
    type: Literal["technical_seo"] = "technical_seo"
    url: str
    httpStatus: int
    canonical: str | None
    robots: str | None
    structuredDataBlocks: int
    title: str | None
    metaDescription: str | None


class Image(Strict):
    url: str
    httpStatus: int | None = None
    width: int | None = None
    height: int | None = None
    duplicateOf: str | None = None


class MediaData(Strict):
    type: Literal["images_media"] = "images_media"
    images: list[Image]
    visualChecks: list["VisualCheck"] = Field(default_factory=list)


class VisualCheck(Strict):
    imageIndex: int = Field(ge=0, le=19)
    issue: Literal["blur", "cropped_product", "text_overlay", "possible_product_mismatch"]


class ShippingOption(Strict):
    skuId: str
    available: bool
    service: str
    priceMinor: int | None
    estimate: str | None


class DeliveryData(Strict):
    type: Literal["delivery_eligibility"] = "delivery_eligibility"
    channel: str
    seller: str
    options: list[ShippingOption]


class FeedbackData(Strict):
    type: Literal["customer_feedback"] = "customer_feedback"
    reviewsObserved: int = Field(ge=0)
    averageRating: float | None = Field(ge=0, le=5)
    distribution: dict[str, int]


class ProfitData(Strict):
    type: Literal["profitability"] = "profitability"
    components: list[Price]
    completeContributionAvailable: Literal[False] = False


class FunnelData(Strict):
    type: Literal["conversion_funnel"] = "conversion_funnel"
    # No reporting source is configured in the VTEX-only release.
    sourceAvailable: Literal[False] = False


Payload = Annotated[
    CatalogData
    | SalesData
    | PricingData
    | InventoryData
    | PageData
    | SEOData
    | MediaData
    | DeliveryData
    | FeedbackData
    | ProfitData
    | FunnelData,
    Field(discriminator="type"),
]


class Coverage(Strict):
    limitations: list[str] = Field(default_factory=list)


class HistoricalPoint(Strict):
    observedAt: str
    data: PricingData | InventoryData


class ObservationHistory(Strict):
    firstObservedAt: str
    lastObservedAt: str
    observedPoints: int
    gapCount: int
    truncated: bool
    recentSamples: list[HistoricalPoint]


class AnalysisIssue(Strict):
    id: str
    rule: str
    version: str = "1"
    product_id: str
    field: str
    nature: Literal["erro_confirmado", "possivel_inconsistencia", "melhoria_editorial"]
    severity: Literal["alta", "media", "baixa"]
    problem: str
    evidence: list[Evidence] = Field(min_length=1, max_length=10)
    reviewable: Literal[False] = False


class AnalysisResult(Strict):
    status: Status
    version: str = "1"
    data: Payload | None = None
    reasonCode: str | None = None
    source: str = "vtex"
    observedAt: str | None
    coverage: Coverage = Field(default_factory=Coverage)
    rulesVersion: str | None = None
    promptVersion: str | None = None
    model: str | None = None
    history: ObservationHistory | None = None
    issues: list[AnalysisIssue] = Field(default_factory=list)


def result(status: Status, data=None, reason=None, limitations=(), source="vtex") -> dict:
    from catalog_ai.db import now

    return AnalysisResult(
        status=status,
        data=data,
        reasonCode=reason,
        source=source,
        observedAt=None if status in ("queued", "running") else now().isoformat(),
        coverage=Coverage(limitations=list(limitations)),
    ).model_dump(mode="json")


def initial_results(
    selected: list[str], product_ids: list[str], parameters: dict, complete=False
) -> dict:
    return {
        "schemaVersion": "2",
        "requestedAnalyses": selected,
        "completeAudit": complete,
        "parameters": parameters,
        "products": {
            product_id: {
                "snapshot": {},
                "findings": [],
                "coverage": [],
                "partial": True,
                "analyses": {kind: result("queued") for kind in selected},
            }
            for product_id in product_ids
        },
        "errors": [],
        "progress": 0,
    }


def catalog_sections(product: dict, selected: list[str]) -> dict:
    sections = {}
    for kind in ("catalog_quality", "catalog_seo"):
        if kind not in selected:
            continue
        findings = [
            f
            for f in product["findings"]
            if (f.get("area", "").casefold().strip() == "seo") == (kind == "catalog_seo")
            and (kind != "catalog_seo" or f.get("origin") == "python")
        ]
        sections[kind] = result(
            "partial" if product["partial"] and kind != "catalog_seo" else "completed",
            {
                "type": kind,
                "checksExecuted": 3 if kind == "catalog_seo" else 4,
                "findings": findings,
            },
            product.get("reason") if kind != "catalog_seo" else None,
            product.get("coverage", [])
            if kind == "catalog_quality"
            else ["duplicate_check_known_snapshots_only"],
        )
        sections[kind].update(
            rulesVersion=product.get("rulesVersion", "1"),
            promptVersion=product.get("promptVersion", "1"),
            model=product.get("model"),
        )
        if kind == "catalog_seo":
            sections[kind].update(version="2", model=None, promptVersion=None)
    return sections


def aggregate(products: dict) -> str:
    states = [a["status"] for p in products.values() for a in p.get("analyses", {}).values()]
    usable = any(s in ("completed", "partial") for s in states)
    return (
        "completed"
        if states and all(s == "completed" for s in states)
        else "partial"
        if usable
        else "failed"
    )


def availability() -> list[dict]:
    return [
        {
            "type": kind,
            "status": "unavailable"
            if kind == "conversion_funnel"
            else "requires_source_validation",
            "requiredContext": list(REGISTRY[kind].required_context),
            "source": REGISTRY[kind].source,
            "sourceAccess": "validated_at_execution",
        }
        for kind in TYPES
    ]


@dataclass(frozen=True)
class AnalysisSpec:
    source: str
    required_context: tuple[str, ...] = ()
    version: str = "1"


REGISTRY: dict[AnalysisType, AnalysisSpec] = {
    "catalog_quality": AnalysisSpec("catalog"),
    "catalog_seo": AnalysisSpec("catalog"),
    "sales_performance": AnalysisSpec("orders"),
    "conversion_funnel": AnalysisSpec("unconfigured_reporting"),
    "pricing_promotions": AnalysisSpec("pricing"),
    "inventory_availability": AnalysisSpec("logistics"),
    "product_page": AnalysisSpec("published_storefront"),
    "images_media": AnalysisSpec("catalog_assets"),
    "technical_seo": AnalysisSpec("published_storefront"),
    "delivery_eligibility": AnalysisSpec("checkout_simulation", ("postalCode",)),
    "customer_feedback": AnalysisSpec("optional_native_reviews"),
    "profitability": AnalysisSpec("pricing_cost_components"),
}
