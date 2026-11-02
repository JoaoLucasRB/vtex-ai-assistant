import html
import math
import re

from catalog_ai.domain import CategoryProfile, Evidence, Finding, Nature, Product

RULES_VERSION = "2"


def plain(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", "", value))).strip()


def valid_gtin(value: str) -> bool:
    if not value.isdigit() or len(value) not in (8, 12, 13, 14):
        return False
    total = sum(int(n) * (3 if i % 2 == 0 else 1) for i, n in enumerate(value[-2::-1]))
    return (10 - total % 10) % 10 == int(value[-1])


def audit(
    product: Product, profile: CategoryProfile | None = None, peers: list[Product] | None = None
) -> tuple[list[Finding], list[str]]:
    findings: list[Finding] = []
    coverage = [] if profile and profile.approved else ["categoria_sem_perfil_aprovado"]

    def add(
        rule,
        area,
        field,
        problem,
        value,
        severity="media",
        nature=Nature.ERROR,
        suggestion=None,
        sku_id=None,
        action="revisar",
    ):
        findings.append(
            Finding(
                rule=rule,
                area=area,
                product_id=product.id,
                sku_id=sku_id,
                field=field,
                problem=problem,
                severity=severity,
                nature=nature,
                suggestion=suggestion,
                evidence=[Evidence(field=field, value=str(value))],
                action=action,
            )
        )

    required = ["name", "description"] + (profile.required if profile and profile.approved else [])
    for field in dict.fromkeys(required):
        value = getattr(product, field, product.specifications.get(field, ""))
        if not plain(str(value)):
            add(
                "required." + field,
                "completude",
                field,
                "Informação obrigatória ausente",
                value,
                "alta" if field == "name" else "media",
                action="preencher",
            )
    if profile and profile.approved:
        for field, spec_rule in profile.specifications.items():
            rule = spec_rule.model_dump(exclude_none=True)
            value = product.specifications.get(field, "")
            if not value:
                continue
            if "allowed" in rule and value not in rule["allowed"]:
                add("spec.allowed", "especificacoes", field, "Valor fora da lista permitida", value)
            if rule.get("type") == "number":
                try:
                    numeric = value
                    if rule.get("unit") and numeric.casefold().endswith(rule["unit"].casefold()):
                        numeric = numeric[: -len(rule["unit"])].strip()
                    number = float(numeric.replace(",", "."))
                    if not math.isfinite(number):
                        raise ValueError()
                    if number < rule.get("min", float("-inf")) or number > rule.get(
                        "max", float("inf")
                    ):
                        raise ValueError()
                except ValueError:
                    add(
                        "spec.number",
                        "especificacoes",
                        field,
                        "Número inválido para a regra",
                        value,
                    )
            if rule.get("unit") and not value.casefold().endswith(rule["unit"].casefold()):
                add("spec.unit", "especificacoes", field, "Unidade ausente ou incompatível", value)
    for sku in product.skus:
        for gtin in sku.get("gtins", []):
            if not valid_gtin(str(gtin)):
                add(
                    "sku.gtin",
                    "especificacoes",
                    "gtin",
                    "GTIN inválido",
                    gtin,
                    sku_id=str(sku["id"]),
                )
    for field in ("name", "description"):
        value = plain(getattr(product, field))
        if value.casefold() in ("teste", "produto teste", "lorem ipsum", "descrição aqui"):
            add("editorial.placeholder", "editorial", field, "Texto provisório no cadastro", value)
    for field in ("seo_title", "meta_description", "slug"):
        value = getattr(product, field)
        if not plain(value):
            add(
                "seo.missing." + field,
                "seo",
                field,
                "Campo SEO ausente",
                value,
                "baixa",
                Nature.EDITORIAL,
                action="preencher",
            )
    if product.slug and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", product.slug):
        add(
            "seo.slug",
            "seo",
            "slug",
            "Revisar formato do slug",
            product.slug,
            "baixa",
            Nature.EDITORIAL,
            action="revisar_redirecionamentos",
        )
    for field in ("seo_title", "meta_description"):
        value = plain(getattr(product, field)).casefold()
        matches = [
            p.id
            for p in peers or []
            if p.id != product.id and value and plain(getattr(p, field)).casefold() == value
        ]
        if matches:
            add(
                "seo.duplicate." + field,
                "seo",
                field,
                "Conteúdo idêntico em outros produtos: " + ", ".join(matches[:10]),
                getattr(product, field),
                "baixa",
                Nature.EDITORIAL,
            )
    return findings, coverage
