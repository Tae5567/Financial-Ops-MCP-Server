from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("finops")


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def ping(name: str) -> dict:
    # Health check. Returns a greeting to confirm server works
    return {"status": "ok", "message": f"Hello, {name}, FinOps MCP server is running."}

if __name__ == "__main__":
    mcp.run() 