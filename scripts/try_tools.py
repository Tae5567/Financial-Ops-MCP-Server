# A tiny MCP CLIENT: starts server.py, discovers its tools, and calls them

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

YESTERDAY = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()


async def call(session: ClientSession, name: str, args: dict) -> None:
    print(f"\n=== {name}({json.dumps(args)})")
    result = await session.call_tool(name, args)
    if result.is_error:
        print("ERROR:", result.content[0].text)
    else:
        print(json.dumps(result.structured_content, indent=2)[:1500])


async def main() -> None:
    server = StdioServerParameters(command=sys.executable, args=["server.py"])
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # 1. Discovery
            tools = await session.list_tools()
            print("Discovered tools:")
            for t in tools.tools:
                print(f"  - {t.name}: {t.description.splitlines()[0]}")

            # 2. Invocation
            await call(session, "get_settlement_status", {"business_date": YESTERDAY})
            await call(session, "get_transactions", {
                "start_date": YESTERDAY, "end_date": YESTERDAY,
                "settlement_state": "not_settled"})
            await call(session, "get_merchant_summary", {
                "merchant_id": "M003", "start_date": "2026-01-01", "end_date": "2026-01-31"})

            # 3. Bad inputs: these should fail cleanly, not crash
            await call(session, "get_merchant_summary", {
                "merchant_id": "M999", "start_date": YESTERDAY, "end_date": YESTERDAY})
            await call(session, "get_transactions", {
                "start_date": "2026-01-01", "end_date": "2026-06-01"})
            await call(session, "get_transactions", {
                "start_date": YESTERDAY, "end_date": YESTERDAY, "merchant_id": "1; DROP TABLE merchants"})


if __name__ == "__main__":
    asyncio.run(main())