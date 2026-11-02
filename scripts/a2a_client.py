import asyncio
import json
import os
from uuid import uuid4

import httpx
from a2a.client import A2AClient
from a2a.types import (
    Message,
    MessageSendParams,
    Part,
    Role,
    SendMessageRequest,
    TextPart,
)


async def main():
    token = os.environ["CATALOG_API_TOKEN"]
    url = os.environ.get("CATALOG_API_URL", "http://localhost:8000")
    async with httpx.AsyncClient(
        headers={"Authorization": "Bearer " + token}, timeout=30
    ) as http:
        client = A2AClient(http, url=url + "/a2a/")
        message = Message(
            message_id=str(uuid4()),
            role=Role.user,
            parts=[
                Part(
                    root=TextPart(
                        text=json.dumps(
                            {
                                "productIds": os.environ.get("PRODUCT_IDS", "1").split(
                                    ","
                                ),
                                "idempotencyKey": os.environ.get(
                                    "REQUEST_KEY", "a2a-smoke"
                                ),
                            }
                        )
                    )
                )
            ],
        )
        result = await client.send_message(
            SendMessageRequest(
                id=str(uuid4()), params=MessageSendParams(message=message)
            )
        )
        print(result.model_dump_json())


asyncio.run(main())
