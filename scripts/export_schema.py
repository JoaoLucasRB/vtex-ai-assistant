from pathlib import Path

from catalog_ai.graphql_api import schema

root = Path(__file__).resolve().parents[1]
(root / "contracts/graphql/schema.graphql").write_text(
    schema.as_str(), encoding="utf-8"
)
