"""ORW-1334 (Dependabot #3287, mcp 1.x -> 2.x): the built-in MCP servers answer over real stdio through the front end's own manager, and the
streamable-HTTP connect uses the mcp 2 transport. Fakes only: the image server's tool list and an unknown-tool call need no network or key."""
import pytest
import asyncio
import importlib
import inspect
import os
import sys
from pathlib import Path

FE = Path(__file__).resolve().parent.parent


def test_every_builtin_server_builds_through_the_one_door_and_has_no_1x_decorators():
    for f in ("email", "image_gen", "memory", "rag"):
        src = (FE / "mcp_servers" / f"{f}_server.py").read_text()
        assert "@server.list_tools" not in src and "@server.call_tool" not in src, f
        assert f'build_server("{f}", list_tools, call_tool)' in src, f


def test_the_image_server_lists_its_tool_and_refuses_an_unknown_one_over_real_stdio():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=[str(FE / "mcp_servers" / "image_gen_server.py")], env={**os.environ, "PYTHONPATH": str(FE)})
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = await s.list_tools()
                assert [t.name for t in tools.tools] == ["generate_image"]
                bad = await s.call_tool("nope", {})
                assert "Unknown tool" in bad.content[0].text
                empty = await s.call_tool("generate_image", {})
                assert "prompt is required" in empty.content[0].text

    asyncio.run(asyncio.wait_for(go(), 60))


def test_the_manager_connects_http_with_the_mcp2_transport():
    from src import mcp_manager
    src = inspect.getsource(mcp_manager)
    assert "streamable_http_client(url, http_client=httpx2.AsyncClient(auth=provider))" in src and "streamablehttp_client" not in src
    importlib.import_module("mcp.client.streamable_http").streamable_http_client
    importlib.import_module("httpx2")


def test_owned_stack_enters_and_exits_in_one_task_and_a_failed_enter_unwinds():
    """ORW-1334: the contexts a connect enters are exited by the SAME task (mcp 2's task groups need it; the old cross-task close hung the loop at shutdown),
    and a connect that fails part-way unwinds what it entered and re-raises to the caller."""
    import asyncio
    import contextlib
    from src.mcp_manager import _OwnedStack

    seen = {}

    @contextlib.asynccontextmanager
    async def ctx():
        seen["enter"] = asyncio.current_task()
        try:
            yield "value"
        finally:
            seen["exit"] = asyncio.current_task()

    async def enter(stack):
        return await stack.enter_async_context(ctx())

    async def boom(stack):
        await stack.enter_async_context(ctx())
        raise RuntimeError("connect failed")

    async def main():
        value, owner = await _OwnedStack.open(enter)
        assert value == "value" and "exit" not in seen
        await owner.aclose()
        assert seen["enter"] is seen["exit"] and seen["enter"] is not asyncio.current_task()
        seen.clear()
        with pytest.raises(RuntimeError):
            await _OwnedStack.open(boom)
        assert "exit" in seen  # the half-open stack was unwound

    asyncio.run(main())
