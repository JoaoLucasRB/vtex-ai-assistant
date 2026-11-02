"""Owner-scoped, finite chat orchestration with durable turn fencing/idempotency."""

import asyncio
import hashlib
import json
import math
import re
from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from catalog_ai import chat_ai
from catalog_ai.db import Job, Record, database, now, uid
from catalog_ai.diagnostics import classify, emit, scope
from catalog_ai.security import authorize
from catalog_ai.token_budget import BudgetExceeded

UUID_PATTERN = r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b"


def phrase(lang, pt, en):
    return en if lang == "en" else pt


def public_entry(row):
    value = {
        key: row.data[key]
        for key in ("id", "message", "answer", "at", "state", "auditId", "type")
        if key in row.data
    } | {"id": row.id}
    if row.key.startswith("chat:"):
        value["clientMessageId"] = row.key[5:]
    if row.data.get("state") == "processing":
        value["retryAfter"] = row.data.get("lease_until")
    return value


def claim(actor, message, client_id):
    stamp = now()
    owner = uid()
    key = "chat:" + client_id
    digest = hashlib.sha256(message.encode()).hexdigest()
    with database(actor.tenant_id, actor.user_id) as db:
        identifier = uid()
        db.execute(
            insert(Record)
            .values(
                id=identifier,
                tenant_id=actor.tenant_id,
                owner_user_id=actor.user_id,
                kind="conversation",
                key=key,
                created_at=stamp,
                data={
                    "id": identifier,
                    "message": message,
                    "answer": "",
                    "at": stamp.isoformat(),
                    "state": "pending",
                    "message_hash": digest,
                    "model_calls": 0,
                },
            )
            .on_conflict_do_nothing()
        )
        row = db.scalar(
            select(Record).where(Record.kind == "conversation", Record.key == key).with_for_update()
        )
        if row.data.get("message_hash") != digest:
            raise HTTPException(409, "Identificador da mensagem já utilizado")
        if row.data["state"] in ("completed", "failed"):
            return row.id, None, public_entry(row)
        if (
            row.data["state"] == "processing"
            and row.data.get("lease_until", "") > stamp.isoformat()
        ):
            result = public_entry(row)
            result["answer"] = phrase(
                chat_ai.language(message),
                "Solicitação em processamento. Aguarde.",
                "Your request is processing. Please wait.",
            )
            return row.id, None, result
        row.data = {
            **row.data,
            "state": "processing",
            "lease_owner": owner,
            "lease_until": (stamp + timedelta(seconds=60)).isoformat(),
        }
        return row.id, owner, None


def update(actor, identifier, owner, **values):
    with database(actor.tenant_id, actor.user_id) as db:
        row = db.get(Record, identifier, with_for_update=True)
        if not row or row.data.get("lease_owner") != owner:
            raise HTTPException(409, "A solicitação foi retomada em outra conexão")
        row.data = {**row.data, **values}
        return dict(row.data)


def slot(actor, identifier, owner):
    with database(actor.tenant_id, actor.user_id) as db:
        row = db.get(Record, identifier, with_for_update=True)
        if not row or row.data.get("lease_owner") != owner or row.data.get("model_calls", 0) >= 2:
            raise chat_ai.InvalidModelOutput()
        row.data = {**row.data, "model_calls": row.data.get("model_calls", 0) + 1}


def context(actor, identifier):
    with database(actor.tenant_id, actor.user_id) as db:
        rows = list(
            db.scalars(
                select(Record)
                .where(Record.kind == "conversation", Record.id != identifier)
                .order_by(Record.created_at.desc(), Record.id.desc())
                .limit(10)
            )
        )
        references: dict = {}
        history = []
        remaining = 8000
        for index, row in enumerate(rows):
            if index == 0 and row.data.get("pendingProductIds"):
                references["pending_product_ids"] = row.data["pendingProductIds"]
                references["pending_analyses"] = row.data.get("pendingAnalyses", [])
            if not references.get("audit_id") and row.data.get("auditId"):
                references.update(
                    {
                        "audit_id": row.data["auditId"],
                        "product_ids": row.data.get("productIds", []),
                    }
                )
            entry = {}
            for key in ("message", "answer"):
                value = str(row.data.get(key, ""))[: min(remaining, 1000)]
                remaining -= len(value)
                entry[key] = value
            history.append(entry)
        if references.get("audit_id"):
            job = db.get(Job, references["audit_id"])
            pending = references.get("pending_product_ids")
            pending_analyses = references.get("pending_analyses", [])
            references = {"audit_id": job.id, "product_ids": job.product_ids} if job else {}
            if pending:
                references["pending_product_ids"] = pending
                references["pending_analyses"] = pending_analyses
        return list(reversed(history)), references


def command(message):
    if message.lower() in ("/audit", "/auditar", "/status"):
        return chat_ai.Intent(
            kind="clarify", language="en" if message.lower() == "/audit" else "pt"
        )
    match = re.fullmatch(r"/(auditar|audit)\s+(.+)", message, re.I)
    if match:
        values = re.findall(r"\d+", match[2])
        if not re.fullmatch(r"[\d\s,]+", match[2]) or not values:
            return chat_ai.Intent(
                kind="clarify", language="en" if match[1].lower() == "audit" else "pt"
            )
        return chat_ai.Intent(
            kind="audit",
            product_ids=values,
            analyses=["catalog_quality", "catalog_seo"],
            language="en" if match[1].lower() == "audit" else "pt",
        )
    if message.lower().startswith("/status "):
        value = message[8:].strip()
        if re.fullmatch(UUID_PATTERN, value):
            return chat_ai.Intent(kind="status", audit_id=value)
        return chat_ai.Intent(kind="clarify")
    return None


def guard_intent(message):
    lang = chat_ai.language(message)
    if re.search(r"\bskus?\b", message, re.I):
        return chat_ai.Intent(kind="clarify", language=lang)
    if re.search(
        r"\b(approve|aprovar|aprove|apply|aplique|delete|excluir|exclua|shell|sql)\b",
        message,
        re.I,
    ):
        return chat_ai.Intent(kind="unsupported", language=lang)
    if re.search(r"^(how (do i|can i|to)|como (eu|posso|faço))\b", message, re.I):
        return chat_ai.Intent(kind="help", language=lang)
    if re.search(r"\b(não|nao|do not|don't)\s+(audit|audite|check|analise)\b", message, re.I):
        return chat_ai.Intent(kind="clarify", language=lang)
    return None


def validated_products(intent, message, references):
    if any(not re.fullmatch(r"\d{1,30}", value) for value in intent.product_ids):
        return []
    # UUID components and numbers mentioned only in historical prose are not product identifiers.
    literal_context = re.sub(UUID_PATTERN, "", message)
    literal_context = re.sub(
        r"\b\d+\s*(?:days?|dias?|months?|meses|anos?|years?)\b", "", literal_context, flags=re.I
    )
    literal_context = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "", literal_context)
    literal_context = re.sub(
        r"\b(?:cep|postal code)\s*[:=]?\s*\d{5}-?\d{3}\b", "", literal_context, flags=re.I
    )
    explicit = set(re.findall(r"\b\d+\b", literal_context))
    allowed = (
        explicit
        | set(references.get("pending_product_ids", []))
        | set(references.get("product_ids", []) if intent.reference == "previous" else [])
    )
    products = list(dict.fromkeys(intent.product_ids))
    return products if products and set(products) <= allowed else []


def compact_report(report, message=""):
    findings = []
    coverage = []
    partial_reasons = []
    for product_id, result in report.get("results", {}).get("products", {}).items():
        coverage.extend(result.get("coverage", []))
        if result.get("reason") in (
            "evidencias_rejeitadas",
            "falha_na_inferencia",
            "saida_invalida",
            "groq_nao_configurado",
        ):
            partial_reasons.append(result["reason"])
        all_findings = result.get("findings", []) + [
            issue
            for section in result.get("analyses", {}).values()
            for issue in section.get("issues", [])
        ]
        for finding in all_findings:
            findings.append(
                {
                    "finding_id": finding["id"],
                    "product_id": product_id,
                    "field": str(finding.get("field", ""))[:100],
                    "rule": str(finding.get("rule", ""))[:100],
                    "origin": "python" if finding.get("origin") == "python" else "ai",
                    "problem": str(finding.get("problem", ""))[:600],
                    "severity": finding.get("severity", "baixa"),
                    "action": str(finding.get("action", "revisar"))[:50],
                    "evidence": [
                        {
                            "field": str(e.get("field", ""))[:100],
                            "value": str(e.get("value", ""))[:400],
                        }
                        for e in finding.get("evidence", [])[:3]
                    ],
                }
            )
    findings.sort(
        key=lambda f: ({"alta": 0, "media": 1, "baixa": 2}.get(f["severity"], 3), f["finding_id"])
    )
    candidates = findings
    mentioned = set(re.findall(r"\b\d+\b", re.sub(UUID_PATTERN, "", message)))
    product_matches = [item for item in candidates if item["product_id"] in mentioned]
    if product_matches:
        candidates = product_matches
    aliases = {
        "slug": "slug",
        "title": "title",
        "título": "title",
        "meta": "meta",
        "description": "description",
        "descrição": "description",
        "name": "name",
        "nome": "name",
        "gtin": "gtin",
        "ean": "gtin",
    }
    terms = {
        value
        for key, value in aliases.items()
        if re.search(r"\b" + re.escape(key) + r"\b", message, re.I)
    }
    field_matches = [
        item
        for item in candidates
        if any(term in item["field"].lower() or term in item["rule"].lower() for term in terms)
    ]
    if field_matches:
        candidates = field_matches
    selected: list[dict] = []
    for finding in candidates[:20]:
        if len(json.dumps(selected + [finding], ensure_ascii=False)) > 14000:
            break
        selected.append(finding)
    return {
        "audit_id": report["id"],
        "analyses": [
            {
                "product_id": product_id,
                "type": kind,
                "status": section["status"],
                "reason": section.get("reasonCode"),
                "metrics": module_metrics(section.get("data")),
            }
            for product_id, product in report.get("results", {}).get("products", {}).items()
            for kind, section in product.get("analyses", {}).items()
        ][:20],
        "state": report["state"],
        "product_count": report["productCount"],
        "finding_count": len(findings),
        "progress": max(
            0,
            min(
                1,
                float(
                    report.get("results", {}).get(
                        "progress",
                        len(report.get("results", {}).get("products", {}))
                        / max(1, report["productCount"]),
                    )
                ),
            ),
        ),
        "coverage": list(dict.fromkeys(coverage)),
        "partial_reasons": list(dict.fromkeys(partial_reasons)),
        "findings": selected,
        "omitted_findings": len(findings) - len(selected),
    }


def summary(report, lang):
    state = {
        "queued": ("na fila", "queued"),
        "running": ("em andamento", "running"),
        "completed": ("concluída", "completed"),
        "partial": ("parcial", "partially completed"),
        "failed": ("falhou", "failed"),
        "cancelled": ("cancelada", "cancelled"),
    }.get(report["state"], ("desconhecido", "unknown"))
    label = state[1 if lang == "en" else 0]
    answer = phrase(
        lang,
        f"Auditoria {report['audit_id']}: {label}. {report['product_count']} produtos solicitados; {report['finding_count']} apontamentos.",
        f"Audit {report['audit_id']}: {label}. {report['product_count']} requested products; {report['finding_count']} findings.",
    )
    progress = report.get("progress", 0)
    progress = round(progress * 100) if math.isfinite(progress) else 0
    answer += " " + phrase(lang, f"Progresso: {progress}%.", f"Progress: {progress}%.")
    for section in report.get("analyses", []):
        answer += "\n" + f"{section['product_id']} · {section['type']}: {section['status']}"
        if section.get("reason"):
            answer += " · " + section["reason"]
        for metric in section.get("metrics", []):
            answer += "\n" + metric
    if report["state"] != "completed":
        answer += " " + phrase(
            lang,
            "A análise não representa aprovação completa.",
            "This is not a complete clean bill of health.",
        )
    reasons = {
        "evidencias_rejeitadas": (
            "Alguns apontamentos da IA foram excluídos porque não passaram na validação de evidências.",
            "Some AI findings were excluded because they failed evidence validation.",
        ),
        "falha_na_inferencia": (
            "A etapa de análise por IA falhou.",
            "The AI analysis stage failed.",
        ),
        "saida_invalida": (
            "A resposta da IA não passou na validação de formato.",
            "The AI response failed output validation.",
        ),
        "groq_nao_configurado": (
            "A análise por IA não está configurada neste ambiente.",
            "AI analysis is not configured in this environment.",
        ),
    }
    for reason in report.get("partial_reasons", []):
        answer += " " + phrase(lang, *reasons[reason])
    if "categoria_sem_perfil_aprovado" in report["coverage"]:
        answer += " " + phrase(
            lang,
            "A categoria não tem perfil aprovado: foram aplicadas regras gerais, sem requisitos específicos validados para essa categoria.",
            "The category has no approved profile: general rules were applied, without validated category-specific requirements.",
        )
    if report["omitted_findings"]:
        answer += " " + phrase(
            lang,
            f"Exibindo {len(report['findings'])} de {report['finding_count']} apontamentos.",
            f"Showing {len(report['findings'])} of {report['finding_count']} findings.",
        )
    return answer


def render_findings(report, lang, choices=None):
    available = {item["finding_id"]: item for item in report["findings"]}
    if choices is not None and (
        len(set(c.finding_id for c in choices)) != len(choices)
        or any(c.finding_id not in available for c in choices)
    ):
        emit(
            "output_validation",
            stage="ai",
            outcome="failure",
            severity="warning",
            error_code="invalid_output",
        )
        choices = None
    selected = (
        [(available[c.finding_id], c.focus) for c in choices]
        if choices
        else [(f, "meaning") for f in report["findings"]]
    )
    selected.sort(key=lambda item: {"alta": 0, "media": 1, "baixa": 2}.get(item[0]["severity"], 3))
    lines = []
    for item, focus in selected:
        rule = item["rule"]
        meaning = phrase(
            lang,
            "Revise a informação com base nas evidências da análise.",
            "Review this information using the analysis evidence.",
        )
        if item["origin"] == "python" and rule.startswith(("seo.missing.", "required.")):
            meaning = phrase(
                lang,
                "O campo está vazio ou sem informação útil.",
                "The field is empty or contains no useful information.",
            )
        elif item["origin"] == "python" and rule == "sku.gtin":
            meaning = phrase(
                lang,
                "O GTIN não passou na validação de formato ou dígito verificador.",
                "The GTIN failed its format or check-digit validation.",
            )
        elif item["origin"] == "python" and rule == "seo.slug":
            meaning = phrase(
                lang,
                "O slug está fora do formato esperado. Revise redirecionamentos antes de alterá-lo.",
                "The slug does not match the expected format. Review redirects before changing it.",
            )
        if focus == "fix":
            meaning += " " + phrase(
                lang,
                "Use somente informações comprovadas e revise a sugestão na interface.",
                "Use verified facts only and review the suggestion in the interface.",
            )
        severity = (
            {"alta": "high", "media": "medium", "baixa": "low"}.get(
                item["severity"], item["severity"]
            )
            if lang == "en"
            else item["severity"]
        )
        lines.append(
            f"[{item['finding_id']}] {item['field']} ({severity}): {meaning} "
            + phrase(lang, "Apontamento registrado: ", "Recorded finding: ")
            + item["problem"]
        )
        for evidence in item["evidence"]:
            lines.append(
                phrase(lang, "Evidência: ", "Evidence: ")
                + evidence["field"]
                + " = "
                + evidence["value"]
            )
    return "\n".join(lines)


async def resolve(token, intent, message, references):
    from catalog_ai import services

    identifier = intent.audit_id
    explicit = set(re.findall(UUID_PATTERN, message))
    if identifier:
        if identifier not in explicit and identifier != references.get("audit_id"):
            return None
        return await services.get_audit(token, identifier)
    if intent.reference == "previous" and references.get("audit_id"):
        return await services.get_audit(token, references["audit_id"])
    if intent.reference == "latest":
        return await services.latest_audit(token)
    if intent.reference == "product":
        products = validated_products(intent, message, references)
        return await services.latest_audit(token, products) if products else None
    return None


async def execute(token, actor, identifier, owner, message, data):
    from catalog_ai import services

    lang = chat_ai.language(message)
    history, references = context(actor, identifier)
    intent = (
        chat_ai.Intent.model_validate(data["intent"])
        if data.get("intent")
        else command(message) or guard_intent(message)
    )
    if intent is None:
        slot(actor, identifier, owner)
        intent = await chat_ai.interpret(actor.tenant_id, message, history, references)
    lang = intent.language
    update(
        actor,
        identifier,
        owner,
        intent=intent.model_dump(),
        language=lang,
        router_version=chat_ai.ROUTER_VERSION,
        model=chat_ai.settings().groq_model,
    )
    if intent.kind == "audit":
        products = validated_products(intent, message, references)
        if not products and not intent.product_ids and intent.analyses:
            products = references.get("pending_product_ids", [])
        if not products:
            return phrase(
                lang,
                "Quais IDs de produtos você quer auditar?",
                "Which product IDs would you like to audit?",
            ), {}
        if not intent.analyses:
            return phrase(
                lang,
                "Qual análise deseja? Qualidade do cadastro, SEO do cadastro, vendas, conversão, preços, estoque, página, imagens, SEO técnico, entrega, avaliações, rentabilidade ou auditoria completa?",
                "Which analysis would you like? Catalog quality, catalog SEO, sales, conversion, pricing, inventory, product page, images, technical SEO, delivery, reviews, profitability or complete audit?",
            ), {"pendingProductIds": products}
        if intent.postal_code and intent.postal_code not in re.sub(r"\D", "", message):
            return phrase(
                lang,
                "Informe o CEP explicitamente para analisar entrega.",
                "Please provide the postal code explicitly for delivery analysis.",
            ), {"pendingProductIds": products, "pendingAnalyses": list(intent.analyses)}
        if "delivery_eligibility" in intent.analyses and not intent.postal_code:
            return phrase(
                lang,
                "Qual CEP deseja verificar para entrega?",
                "Which Brazilian postal code should delivery be checked for?",
            ), {"pendingProductIds": products, "pendingAnalyses": list(intent.analyses)}
        parameters = {"postalCode": intent.postal_code} if intent.postal_code else None
        report = await services.start_audit(
            token, products, "chat:" + identifier, list(intent.analyses), parameters
        )
        update(actor, identifier, owner, auditId=report["id"], productIds=report["productIds"])
        return phrase(lang, "Auditoria iniciada: ", "Audit started: ") + report["id"] + phrase(
            lang, ". Produtos: ", ". Products: "
        ) + ", ".join(report["productIds"]), {
            "auditId": report["id"],
            "productIds": report["productIds"],
        }
    if intent.kind == "list":
        page = await services.list_audits(token, first=5, summary_only=True)
        return "\n".join(
            f"{row['id']}: "
            + phrase(
                lang,
                {
                    "completed": "concluída",
                    "partial": "parcial",
                    "queued": "na fila",
                    "running": "em andamento",
                    "failed": "falhou",
                    "cancelled": "cancelada",
                }.get(row["state"], row["state"]),
                row["state"],
            )
            for row in page["nodes"]
        ) or phrase(
            lang,
            "Você ainda não tem auditorias nesta conta.",
            "You have no audits in this account yet.",
        ), {}
    if intent.kind in ("status", "results", "explain"):
        report = await resolve(token, intent, message, references)
        if not report:
            return phrase(
                lang,
                "Qual auditoria? Informe o ID ou peça a sua auditoria mais recente.",
                "Which audit? Provide its ID or ask for your latest audit.",
            ), {}
        compact = compact_report(report, message)
        answer = summary(compact, lang)
        if intent.kind in ("results", "explain"):
            with scope(audit_id=report["id"]):
                choices = None
                if compact["findings"]:
                    try:
                        slot(actor, identifier, owner)
                        explanation = await chat_ai.explain(actor.tenant_id, message, compact)
                        choices = explanation.items
                    except Exception:
                        pass
                answer += "\n" + render_findings(compact, lang, choices)
        return answer, {"auditId": report["id"], "productIds": report["productIds"]}
    if intent.kind == "clarify":
        if re.search(r"\bskus?\b", message, re.I):
            return phrase(
                lang,
                "Informe o ID do produto. Os SKUs vinculados são analisados automaticamente.",
                "Please provide the product ID. Its associated SKUs are audited automatically.",
            ), {}
        return phrase(
            lang,
            "Informe o ID do produto ou da auditoria e o que deseja verificar.",
            "Please provide the product or audit ID and what you want to check.",
        ), {}
    if intent.kind == "unsupported":
        return phrase(
            lang,
            "Posso executar análises de produto conforme as fontes e permissões disponíveis. Aprovações, exports e alterações usam as ações estruturadas da interface; não executo escrita pelo chat.",
            "I can run product analyses when their sources and permissions are available. Use the structured interface for approvals, exports and changes; chat cannot perform writes.",
        ), {}
    return phrase(
        lang,
        "Posso auditar produtos, consultar suas auditorias e explicar os resultados. Por exemplo: “Pode analisar o produto 539?”.",
        "I can audit products, check your audits and explain results. For example: “Audit product 539”.",
    ), {}


def module_metrics(data):
    """Render verified numeric values deterministically, never model-generated claims."""
    if not data:
        return []
    kind = data.get("type")
    if kind == "sales_performance":
        return [f"{data['since']} — {data['until']} ({data['timezone']})"] + [
            f"{b['currency']} / channel {b['channel']} / seller {b['seller']}: units={b['units']}, revenueMinor={b['revenueMinor']}, cancelled units={b['cancelledUnits']}, previous units={b['previousUnits']}"
            for b in data["buckets"][:5]
        ]
    if kind == "inventory_availability":
        return [
            f"SKU {b['skuId']} / warehouse {b['warehouseId']}: total={b['total']}, reserved={b['reserved']}, unlimited={b['unlimited']}"
            for b in data["balances"][:5]
        ]
    if kind == "pricing_promotions":
        return [
            f"SKU {p['skuId']} / channel {p['channel']}: base={p['basePrice']}, effective={p['effectivePrice']}, currency={p['currency']}"
            for p in data["prices"][:5]
        ]
    if kind == "customer_feedback":
        return [f"ratings={data['reviewsObserved']}, average={data['averageRating']}"]
    if kind in ("product_page", "technical_seo"):
        return [f"HTTP={data['httpStatus']}"]
    if kind == "images_media":
        return [f"images examined={len(data['images'])}"]
    if kind == "profitability":
        return [
            "Complete contribution margin unavailable; verified configured components are in the audit details."
        ]
    return []


async def chat(token, message, client_message_id=None):
    message = message.strip()
    if not message or len(message) > 2000:
        raise HTTPException(400, "Mensagem inválida")
    try:
        client_id = str(UUID(client_message_id)) if client_message_id else uid()
    except (ValueError, TypeError):
        raise HTTPException(400, "Identificador da mensagem inválido") from None
    actor = None
    identifier = owner = None
    try:
        async with asyncio.timeout(45):
            actor = await authorize(token)
            identifier, owner, ready = claim(actor, message, client_id)
            if ready:
                return ready
            data = update(actor, identifier, owner)
            answer, extra = await execute(token, actor, identifier, owner, message, data)
            finished = update(actor, identifier, owner, answer=answer, state="completed", **extra)
            return {"clientMessageId": client_id} | {
                key: finished[key]
                for key in ("id", "message", "answer", "at", "state", "auditId")
                if key in finished
            }
    except Exception as exc:
        if actor is None or identifier is None or owner is None:
            raise
        lang = chat_ai.language(message)
        # A committed operation wins over an explanation/network failure or lost response.
        with database(actor.tenant_id, actor.user_id) as db:
            job = db.scalar(select(Job).where(Job.idempotency_key == "chat:" + identifier))
            if job:
                answer = phrase(lang, "Auditoria iniciada: ", "Audit started: ") + job.id
                extra = {"auditId": job.id, "productIds": job.product_ids}
            else:
                extra = {}
                answer = phrase(
                    lang,
                    "Não foi possível concluir agora. Tente novamente ou use /auditar ID ou /status ID.",
                    "I could not complete this right now. Try again or use /audit ID or /status ID.",
                )
                if isinstance(exc, BudgetExceeded):
                    answer = phrase(
                        lang,
                        "O orçamento de IA da conta foi atingido. Os atalhos de consulta continuam disponíveis.",
                        "The account AI budget has been reached. Status shortcuts remain available.",
                    )
                elif isinstance(exc, HTTPException):
                    answer = phrase(
                        lang,
                        "Operação não disponível ou não autorizada. Confira o ID e suas permissões.",
                        "The operation is unavailable or unauthorized. Check the ID and your permissions.",
                    )
                    if exc.status_code == 409:
                        answer = phrase(
                            lang,
                            "Há uma auditoria em andamento nesta conta ou um conflito na solicitação. Aguarde e tente novamente.",
                            "There is an active audit in this account or a request conflict. Please wait and try again.",
                        )
                    elif exc.status_code == 404:
                        answer = phrase(
                            lang,
                            "Não encontrei essa auditoria no seu histórico privado desta conta. Confira o ID.",
                            "I could not find that audit in your private history for this account. Check its ID.",
                        )
        code, status = classify(exc)
        emit(
            "request_failed",
            stage="ai",
            outcome="failure",
            severity="warning",
            error_code="budget_blocked" if isinstance(exc, BudgetExceeded) else code,
            http_status=status,
        )
        finished = update(
            actor, identifier, owner, answer=answer, state="completed" if job else "failed", **extra
        )
        return {"clientMessageId": client_id} | {
            key: finished[key]
            for key in ("id", "message", "answer", "at", "state", "auditId")
            if key in finished
        }
