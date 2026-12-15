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
        if bool(stdio_command) == bool(server_url):
            raise ValueError("Provide exactly one of stdio_command or "
                             "server_url")
        self._stdio_command: Optional[str] = stdio_command
        self._server_url: Optional[str] = server_url
        self._timeout_seconds: float = timeout_seconds
        self.tools: list[ToolSpec] = []
        self.resources: list[dict[str, str]] = []
        self.prompts: list[dict[str, str]] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._session: Optional[ClientSession] = None
        self._thread: Optional[threading.Thread] = None
        self._ready_event: threading.Event = threading.Event()
        self._stop_event: Optional[asyncio.Event] = None
        self._startup_error: Optional[BaseException] = None

    def __enter__(self) -> "MCPClient":
        """Connect to the MCP server upon entering a context manager."""
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Close the MCP connection cleanly when leaving the context."""
        self.stop()

    def start(self) -> None:
        """Start the background event loop thread and wait until connected."""
        if (isinstance(self._thread, threading.Thread) and
                self._thread.is_alive()):
            return
        self._ready_event.clear()
        self._startup_error = None
        self._thread = threading.Thread(
            target=lambda: asyncio.run(self._run_session()),
            daemon=True
        )
        self._thread.start()
        ready = self._ready_event.wait(timeout=self._timeout_seconds)
        if not ready:
            self.stop()
            raise TimeoutError(f"Timeout from {self._timeout_seconds} s")
        if self._startup_error:
            self.stop()
            raise self._startup_error

    def stop(self) -> None:
        """Signal the background MCP session to close and join its thread."""
        if (isinstance(self._loop, asyncio.AbstractEventLoop) and
                not self._loop.is_closed() and
                isinstance(self._stop_event, asyncio.Event)):
            try:
                self._loop.call_soon_threadsafe(self._stop_event.set)
            except RuntimeError:
                pass
        if isinstance(self._thread, threading.Thread):
            self._thread.join(timeout=5.0)
        self._loop = None
        self._session = None
        self._thread = None
        self._stop_event = None

    async def _serve_session(self, read_stream: Any, write_stream: Any) -> None:
        """"""
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            await self._discover_capabilities(session)
            self._session = session
            self._ready_event.set()
            if self._stop_event is not None:
                await self._stop_event.wait()

    async def _run_session(self) -> None:
        """Manage the async transport, session lifecycle, and discovery."""
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        try:
            if self._stdio_command:
                parts = shlex.split(self._stdio_command)
                if not parts:
                    raise ValueError("Stdio command not valid")
                params = StdioServerParameters(command=parts[0],
                                               args=parts[1:],
                                               env=dict(os.environ))
                async with stdio_client(params) as (read_stream, write_stream):
                    await self._serve_session(read_stream, write_stream)
            elif self._server_url:
                async with streamable_http_client(self._server_url) as (
                        read_stream, write_stream):
                    await self._serve_session(read_stream, write_stream)
        except BaseException as err:
            if not self._ready_event.is_set():
                self._startup_error = err
        finally:
            self._session = None
            self._ready_event.set()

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
