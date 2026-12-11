"""Synchronous MCP client wrapper supporting stdio and streamable HTTP.

Runs the async MCP ClientSession in a dedicated background event-loop thread
so synchronous sandbox managers and REPLs can discover and invoke MCP tools,
resources, and prompts safely.
"""

from concurrent.futures import Future
from typing import Any, Callable, Optional
import asyncio
import os
import shlex
import threading

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
import mcp.types as mcp_types

from src.sandbox.manual import ToolSpec


def _bind_tool_arguments(
    schema: dict[str, Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    """Bind positional and keyword Python arguments to an MCP argument dict.

    Args:
        schema: Tool JSON Schema containing 'properties' and 'required'.
        args: Positional arguments passed from sandboxed Python code.
        kwargs: Keyword arguments passed from sandboxed Python code.

    Returns:
        Dictionary mapping parameter names to argument values.
    """
    prop: dict[str, dict[str, Any]] = dict(
        schema.get("properties", {}))
    req: list[str] = list(schema.get("required", []))
    tool_args: dict[str, Any] = {}
    param_names = sorted(prop.keys(), key=lambda name: name not in req)

    if len(args) > len(param_names):
        raise TypeError(f"Expected at most {len(param_names)} "
                        f"positional arguments, got {len(args)}")
    for index, val in enumerate(args):
        tool_args[param_names[index]] = val
    for key, value in kwargs.items():
        if key in tool_args:
            raise TypeError(f"Got multiple values for arg '{key}'")
        else:
            tool_args[key] = value
    return tool_args


def _extract_tool_result(result: mcp_types.CallToolResult) -> Any:
    """Convert an MCP CallToolResult into a Python string or structured value.

    Args:
        result: Raw result returned by ClientSession.call_tool.

    Returns:
        Extracted text content or structured payload.

    Raises:
        RuntimeError: If the MCP tool reported an error (is_error=True).
    """
    text: list[str] = []
    for b in result.content:
        if isinstance(b, mcp_types.TextContent):
            text.append(b.text)
    res = "\n".join(text)
    if result.is_error:
        raise RuntimeError(res)
    return res if text else result.structured_content


class MCPClient:
    """Synchronous facade over an async MCP ClientSession.

    Attributes:
        tools: List of discovered ToolSpec schemas.
        resources: List of discovered resource metadata dicts.
        prompts: List of discovered prompt metadata dicts.
    """

    def __init__(
        self,
        stdio_command: Optional[str] = None,
        server_url: Optional[str] = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        """Initialize client transport configuration without connecting yet.

        Args:
            stdio_command: Shell command string to spawn an MCP stdio server.
            server_url: Streamable HTTP endpoint URL for a remote MCP server.
            timeout_seconds: Connection startup timeout in seconds.
        """
        # À implémenter :
        # Valider qu'exactement l'un de stdio_command ou server_url est fourni (sinon ValueError).
        # Préparer self.tools, self.resources, self.prompts,
        # _loop, _session, _thread, _ready_event, _stop_event, _startup_error.

    def __enter__(self) -> "MCPClient":
        """Connect to the MCP server upon entering a context manager."""

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Close the MCP connection cleanly when leaving the context."""

    def start(self) -> None:
        """Start the background event loop thread and wait until connected."""

    def stop(self) -> None:
        """Signal the background MCP session to close and join its thread."""

    async def _run_session(self) -> None:
        """Manage the async transport, session lifecycle, and discovery."""

    async def _discover_capabilities(self, session: ClientSession) -> None:
        """Discover tools, resources, and prompts exposed by the MCP server."""

    def call_tool(
        self,
        name: str,
        arguments: Optional[dict[str, Any]] = None,
    ) -> Any:
        """Invoke an MCP tool synchronously and return its parsed output."""

    def read_resource(self, uri: str) -> str:
        """Read an MCP resource synchronously by URI."""

    def get_prompt(
        self,
        name: str,
        arguments: Optional[dict[str, str]] = None,
    ) -> str:
        """Retrieve a formatted MCP prompt synchronously by name."""

    def get_callable_tools(self) -> dict[str, Callable[..., Any]]:
        """Build Python callable wrappers for all discovered MCP tools."""
