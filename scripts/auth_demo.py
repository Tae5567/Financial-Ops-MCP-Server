import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from finops import auth

YESTERDAY = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()

CALLERS = {
    "no key": None,
    "demo_viewer (viewer)": ("demo_viewer", "viewer", None),
    "demo_scoped (analyst, M001+M002 only)": ("demo_scoped", "analyst", ["M001", "M002"]),
    "demo_analyst (analyst)": ("demo_analyst", "analyst", None),
}

REQUESTS = [
    ("get_settlement_status", {"business_date": YESTERDAY, "merchant_id": "M001"}),
    ("find_discrepancies", {"business_date": YESTERDAY}),
    ("find_discrepancies", {"business_date": YESTERDAY, "merchant_id": "M002"}),
    ("find_discrepancies", {"business_date": YESTERDAY, "merchant_id": "M004"}),
]


async def run_as(label: str, api_key: str) -> None:
    print(f"\n######## {label}")
    server = StdioServerParameters(command=sys.executable, args=["server.py"],
                                   env={"FINOPS_API_KEY": api_key})
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = [t.name for t in (await session.list_tools()).tools]
            print("Tools visible:", ", ".join(tools))
            for name, args in REQUESTS:
                result = await session.call_tool(name, args, read_timeout_seconds=30)
                if result.is_error:
                    outcome = result.content[0].text.replace("Error executing tool " + name + ": ", "")
                else:
                    outcome = f"OK ({json.dumps(result.structured_content)[:70]}...)"
                print(f"  {name}({args.get('merchant_id', 'all')}): {outcome}")


async def main() -> None:
    keys = {label: (auth.create_key(*spec) if spec else "") for label, spec in CALLERS.items()}
    try:
        for label, key in keys.items():
            await run_as(label, key)
    finally:
        for spec in CALLERS.values():
            if spec:
                auth.revoke_user(spec[0])


if __name__ == "__main__":
    asyncio.run(main())