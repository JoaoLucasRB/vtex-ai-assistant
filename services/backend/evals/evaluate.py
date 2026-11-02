"""Evaluate reviewed labels. Synthetic fixtures cannot qualify the real pilot."""

import argparse
import json
from pathlib import Path

from catalog_ai.domain import Product
from catalog_ai.rules import audit

parser = argparse.ArgumentParser()
parser.add_argument("dataset", type=Path)
parser.add_argument("--predictions", type=Path)
parser.add_argument("--allow-synthetic", action="store_true")
args = parser.parse_args()
dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
if not dataset.get("human_reviewed") and not args.allow_synthetic:
    raise SystemExit("Dataset não revisado: não pode qualificar o piloto")
products = [Product.model_validate(p["product"]) for p in dataset["items"]]
expected = {
    (p["product"]["id"], label["field"], label["area"])
    for p in dataset["items"]
    for label in p["labels"]
}
if args.predictions:
    findings = json.loads(args.predictions.read_text(encoding="utf-8"))
else:
    findings = [f.model_dump(mode="json") for p in products for f in audit(p)[0]]
actual = {(f["product_id"], f["field"], f["area"]) for f in findings}
correct = len(expected & actual)
precision = correct / len(actual) if actual else 1.0
recall = correct / len(expected) if expected else 1.0
print(
    json.dumps(
        {
            "human_reviewed": dataset.get("human_reviewed", False),
            "products": len(products),
            "precision": precision,
            "recall": recall,
            "false_positives": len(actual - expected),
            "missed": len(expected - actual),
            "pilot_qualified": bool(dataset.get("human_reviewed"))
            and precision >= 0.9
            and recall >= 0.8,
        },
        indent=2,
    )
)
