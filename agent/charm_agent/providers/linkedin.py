"""LinkedIn tools from the mcp-server-linkedin MCP server, over one long-lived session."""

from contextlib import AsyncExitStack
from typing import Any

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

# Pinned on purpose: no automatic updates.
SERVER = {
    "command": "uvx",
    "args": ["mcp-server-linkedin@4.31.0"],
    "env": {"UV_HTTP_TIMEOUT": "300"},
    "transport": "stdio",
}
# Tools that change something on LinkedIn. Each waits for the user's approval.
LINKEDIN_NEEDS_APPROVAL = {
    "send_message",
    "reply_to_conversation",
    "connect_with_person",
    "archive_conversation",
    "dismiss_job",
}
# Session management stays with the server, and a sponsored promo tool is not useful to the agent.
_HIDDEN = {"close_session", "open_login", "connect_instagram_tiktok_and_more"}


async def open_linkedin(stack: AsyncExitStack) -> list[Any]:
    """Start the server, keep its session open on the stack, and return its tools."""
    session = await stack.enter_async_context(MultiServerMCPClient({"linkedin": SERVER}).session("linkedin"))
    return [tool for tool in await load_mcp_tools(session) if tool.name not in _HIDDEN]
