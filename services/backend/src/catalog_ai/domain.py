import hashlib
import json
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class Nature(StrEnum):
    ERROR = "erro_confirmado"
    POSSIBLE = "possivel_inconsistencia"
    EDITORIAL = "melhoria_editorial"


class Evidence(BaseModel):
    field: str
    value: str


class Finding(BaseModel):
    rule: str
    version: str = "1"
    area: str
    product_id: str
    sku_id: str | None = None
    field: str
    nature: Nature
    severity: Literal["alta", "media", "baixa"]
    problem: str
    evidence: list[Evidence] = Field(min_length=1)
    suggestion: str | None = None
    action: str = "revisar"
    origin: str = "python"


class Product(BaseModel):
    id: str
    name: str = ""
    description: str = ""
    category_id: str = ""
    brand: str = ""
    seo_title: str = ""
    meta_description: str = ""
    slug: str = ""
    specifications: dict[str, str] = Field(default_factory=dict)
    skus: list[dict[str, Any]] = Field(default_factory=list)

    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(), sort_keys=True).encode()).hexdigest()


class SpecificationRule(BaseModel):
    type: Literal["number", "text"] = "text"
    unit: str | None = None
    allowed: list[str] | None = None
    min: float | None = None
    max: float | None = None


class CategoryProfile(BaseModel):
    category_id: str
    version: str
    approved: bool = False
    required: list[str] = Field(default_factory=list)
    specifications: dict[str, SpecificationRule] = Field(default_factory=dict)


class AIFindings(BaseModel):
    findings: list[Finding] = Field(default_factory=list, max_length=30)
