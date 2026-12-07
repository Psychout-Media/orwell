"""
_common.py

Shared constants and helpers for built-in MCP servers.
"""

MAX_OUTPUT_CHARS = 10_000
MAX_READ_CHARS = 20_000
SHELL_TIMEOUT = 60
PYTHON_TIMEOUT = 30
SEARCH_TIMEOUT = 30


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    """Truncate text to *limit* characters with a suffix note."""
    if not isinstance(text, str):
        # Tool output is occasionally None or a non-string; len(None) would
        # raise. Coerce so this shared helper never crashes a tool response.
        text = "" if text is None else str(text)
    if len(text) > limit:
        return text[:limit] + f"\n... (truncated, {len(text)} chars total)"
    return text


def build_server(name: str, list_tools, call_tool):
    """The built-in MCP servers' one construction door (ORW-1334): a low-level mcp 2.x ``Server`` from two plain coroutines,
    ``list_tools() -> list[Tool]`` and ``call_tool(name, arguments) -> list[TextContent]``. The 1.x decorator API
    (``@server.list_tools()`` / ``@server.call_tool()``) is gone in mcp 2, so each server hands its two functions here."""
    from mcp import types
    from mcp.server import Server

    async def _on_list_tools(ctx, params):
        return types.ListToolsResult(tools=await list_tools())

    async def _on_call_tool(ctx, params):
        return types.CallToolResult(content=await call_tool(params.name, params.arguments or {}))

    return Server(name, on_list_tools=_on_list_tools, on_call_tool=_on_call_tool)
