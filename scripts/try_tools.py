# A tiny MCP CLIENT: starts server.py, discovers its tools, and calls them

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TODAY = datetime.now(timezone.utc).date()
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()
TOMORROW = (TODAY + timedelta(days=1)).isoformat()


async def call(session: ClientSession, name: str, args: dict, max_chars: int = 1500) -> None:
    print(f"\n=== {name}({json.dumps(args)})")
    # Client-side timeout
    result = await session.call_tool(name, args, read_timeout_seconds=30)
    if result.is_error:
        print("ERROR:", result.content[0].text)
    else:
        print(json.dumps(result.structured_content, indent=2)[:max_chars])


async def main() -> None:
    server = StdioServerParameters(command=sys.executable, args=["server.py"],
                                   env={"FINOPS_API_KEY": os.environ.get("FINOPS_API_KEY", "")})
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # 1. Discovery
            tools = await session.list_tools()
            print("Discovered tools:")
            for t in tools.tools:
                lines = (t.description or "").strip().splitlines()
                print(f"  - {t.name}: {lines[0] if lines else '(NO DESCRIPTION)'}")
                
            await call(session, "whoami", {})

            # 2. Reconciliation
            await call(session, "find_discrepancies", {"business_date": YESTERDAY}, max_chars=4000)
            await call(session, "calculate_expected_settlement",
                       {"merchant_id": "M002", "business_date": YESTERDAY})

            # 3. Error handling
            await call(session, "get_merchant_summary", {
                "merchant_id": "M999", "start_date": YESTERDAY, "end_date": YESTERDAY})
            await call(session, "get_transactions", {
                "start_date": "2026-01-01", "end_date": "2026-06-01"})
            await call(session, "find_discrepancies", {"business_date": TOMORROW})
            await call(session, "get_transactions", {
                "start_date": YESTERDAY, "end_date": YESTERDAY, "merchant_id": "1; DROP TABLE merchants"})


if __name__ == "__main__":
    asyncio.run(main())