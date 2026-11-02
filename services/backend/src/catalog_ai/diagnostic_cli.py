"""Query sanitized diagnostics using an application admin session, never owner credentials."""

import argparse
import base64
import json
import os
import sys
from datetime import datetime
from urllib.parse import urlparse
from uuid import UUID

import httpx

from catalog_ai.diagnostics import Event

QUERY = """query Diagnostics($audit: String, $product: String, $since: DateTime, $until: DateTime,
 $severity: String, $error: String, $after: String, $first: Int!) {
 diagnosticEvents(auditId: $audit, productId: $product, since: $since, until: $until,
 severity: $severity, errorCode: $error, after: $after, first: $first)
}"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read admin-only tenant diagnostics")
    for flag in ("audit", "product", "since", "until", "error", "after"):
        parser.add_argument("--" + flag)
    parser.add_argument("--severity", choices=["info", "warning", "error"])
    parser.add_argument("--first", type=int, default=50)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    token = os.environ.get("CATALOG_API_TOKEN")
    base = os.environ.get("CATALOG_API_URL", "http://127.0.0.1:8000").rstrip("/")
    target = urlparse(base)
    if (
        not token
        or target.username
        or target.password
        or target.query
        or target.fragment
        or not (
            target.scheme == "https"
            or target.scheme == "http"
            and target.hostname in ("localhost", "127.0.0.1", "::1")
        )
    ):
        print(
            "Configure CATALOG_API_TOKEN and a valid HTTPS or loopback CATALOG_API_URL.",
            file=sys.stderr,
        )
        return 1
    try:
        variables = {
            key: getattr(args, key)
            for key in ("audit", "product", "since", "until", "severity", "error", "after", "first")
        }
        response = httpx.post(
            base + "/graphql",
            json={"query": QUERY, "variables": variables},
            headers={"Authorization": "Bearer " + token},
            timeout=15,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("errors"):
            raise ValueError()
        page = payload["data"]["diagnosticEvents"]
        nodes = [
            Event.model_validate(row).model_dump(mode="json", exclude_none=True)
            for row in page["nodes"]
        ]
        cursor = page.get("endCursor")
        if cursor:
            if not isinstance(cursor, str) or len(cursor) > 300:
                raise ValueError()
            stamp, identifier = json.loads(base64.b64decode(cursor, validate=True))
            if datetime.fromisoformat(stamp).tzinfo is None:
                raise ValueError()
            UUID(identifier)
        if args.json:
            print(
                json.dumps(
                    {
                        "nodes": nodes,
                        "endCursor": page["endCursor"],
                        "hasNextPage": bool(page["hasNextPage"]),
                    }
                )
            )
        else:
            for row in nodes:
                print(
                    row["created_at"],
                    row["severity"],
                    row["event"],
                    row.get("audit_id", "-"),
                    row.get("error_code", "-"),
                    row["id"],
                )
            if page["hasNextPage"]:
                # Cursor is validated before display, never reflect arbitrary server strings.
                print("More events available. Use --json to retrieve the pagination cursor.")
        return 0
    except Exception:
        print(
            "Diagnostics unavailable. Check connectivity and your admin session.", file=sys.stderr
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
