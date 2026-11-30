"""LinkedIn tools from the mcp-server-linkedin MCP server, over one long-lived session."""

import asyncio
import shutil
import subprocess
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
SIGN_IN_TIMEOUT = 600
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


def linkedin_available() -> bool:
    return shutil.which("uvx") is not None


def linkedin_signed_in() -> bool:
    """Ask the server whether its saved session is valid: `--status` exits 0 when it is."""
    try:
        done = subprocess.run([SERVER["command"], *SERVER["args"], "--status"], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


async def linkedin_sign_in() -> None:
    """Open the server's sign-in browser window and wait until the person finishes or the time runs out."""
    process = await asyncio.create_subprocess_exec(
        SERVER["command"],
        *SERVER["args"],
        "--login",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), SIGN_IN_TIMEOUT)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError("LinkedIn sign-in timed out after 10 minutes") from None
    if process.returncode != 0:
        detail = stderr.decode(errors="replace").strip().splitlines()
        raise RuntimeError(detail[-1] if detail else "LinkedIn sign-in did not finish")
