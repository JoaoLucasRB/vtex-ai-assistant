import asyncio
import json
import os

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main():
    token = os.environ["CATALOG_API_TOKEN"]
    url = os.environ.get("CATALOG_API_URL", "http://localhost:8000")
    async with streamablehttp_client(
        url + "/mcp/", headers={"Authorization": "Bearer " + token}
    ) as (reader, writer, _):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            tools = await client.list_tools()
            print("Tools:", [t.name for t in tools.tools])
            result = await client.call_tool(
                "start_audit",
                {
                    "product_ids": os.environ.get("PRODUCT_IDS", "1").split(","),
                    "idempotency_key": os.environ.get("REQUEST_KEY", "mcp-smoke"),
                },
            )
            print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False))


asyncio.run(main())
