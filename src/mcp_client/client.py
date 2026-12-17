"""Synchronous MCP client wrapper supporting stdio and streamable HTTP.

Runs the async MCP ClientSession in a dedicated background event-loop thread
so synchronous sandbox managers and REPLs can discover and invoke MCP tools,
resources, and prompts safely.
"""

from concurrent.futures import Future
from typing import Any, Callable, Optional, Coroutine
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
        raise RuntimeError(res or "MCP tool returned an error")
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

    async def _serve_session(
            self, read_stream: Any, write_stream: Any) -> None:
        """Initialize the MCP session, discover capabilities, and keep it open.

        Args:
            read_stream: Incoming message stream from the MCP transport.
            write_stream: Outgoing message stream to the MCP transport.
        """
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
        self.tools = []
        res_tools = await session.list_tools()
        for t in res_tools.tools:
            self.tools.append(
                ToolSpec(name=t.name,
                         description=t.description if t.description else "",
                         input_schema=dict(t.input_schema or {})))

        self.resources = []
        try:
            res_ress = await session.list_resources()
            for r in res_ress.resources:
                self.resources.append(
                    {
                        "uri": str(r.uri),
                        "name": str(r.name) if r.name else "",
                        "description": (str(r.description) if
                                        r.description else ""),
                        "mime_type": str(r.mime_type) if r.mime_type else ""
                    }
                )
        except Exception:
            self.resources = []

        self.prompts = []
        try:
            res_prompts = await session.list_prompts()
            for p in res_prompts.prompts:
                self.prompts.append(
                    {
                        "name": str(p.name),
                        "description": (str(p.description) if
                                        p.description else "")
                    }
                )
        except Exception:
            self.prompts = []

    def _require_session(self) -> ClientSession:
        """Return the active ClientSession or raise if disconnected.

        Returns:
            Active connected ClientSession instance.

        Raises:
            RuntimeError: If the client is not connected.
        """
        if self._session is None:
            raise RuntimeError("MCP client is not connected")
        else:
            return self._session

    def _submit_coro(self, coro: Coroutine[Any, Any, Any]) -> Any:
        """Submit a coroutine to the MCP background loop and wait for result.

        Args:
            coro: Coroutine created from an active ClientSession method.

        Returns:
            Result returned by the awaited coroutine.

        Raises:
            RuntimeError: If the background event loop is not running.
        """
        if self._loop and not self._loop.is_closed():
            future: Future[Any] = asyncio.run_coroutine_threadsafe(
                coro, self._loop)
            return future.result()
        else:
            coro.close()
            raise RuntimeError("MCP loop is closed")

    def call_tool(
        self,
        name: str,
        arguments: Optional[dict[str, Any]] = None,
    ) -> Any:
        """Invoke an MCP tool synchronously and return its parsed output.

        Args:
            name: Name of the MCP tool to invoke.
            arguments: Optional dictionary of named arguments for the tool.

        Returns:
            Parsed text or structured result returned by the tool.

        Raises:
            RuntimeError: If disconnected, invalid response, or tool error.
        """
        session = self._require_session()
        result = self._submit_coro(session.call_tool(name, arguments or {}))
        if isinstance(result, mcp_types.CallToolResult):
            return _extract_tool_result(result)
        else:
            raise RuntimeError(f"Error while calling tool {name}")

    def read_resource(self, uri: str) -> str:
        """Read an MCP resource synchronously by URI.

        Args:
            uri: Resource URI exposed by the MCP server.

        Returns:
            Concatenated text contents of the resource.

        Raises:
            RuntimeError: If disconnected or response type is unexpected.
        """
        session = self._require_session()
        result = self._submit_coro(session.read_resource(uri))
        res: list[str] = []
        if isinstance(result, mcp_types.ReadResourceResult):
            for i in result.contents:
                if isinstance(i, mcp_types.TextResourceContents):
                    res.append(i.text)
                elif isinstance(i, mcp_types.BlobResourceContents):
                    res.append(f"[binary: {i.mime_type}]")
        else:
            raise RuntimeError("MCP disconnected or "
                               "invalid resource response type")
        return "\n".join(res)

    def get_prompt(
        self,
        name: str,
        arguments: Optional[dict[str, str]] = None,
    ) -> str:
        """Retrieve a formatted MCP prompt synchronously by name.

        Args:
            name: Prompt identifier exposed by the MCP server.
            arguments: Optional string template arguments for the prompt.

        Returns:
            Formatted prompt messages joined as text.

        Raises:
            RuntimeError: If disconnected or response type is unexpected.
        """
        session = self._require_session()
        result = self._submit_coro(session.get_prompt(name, arguments))
        res: list[str] = []
        if isinstance(result, mcp_types.GetPromptResult):
            for m in result.messages:
                if isinstance(m.content, mcp_types.TextContent):
                    res.append(f"{m.role}: {m.content.text}")
        else:
            raise RuntimeError("MCP disconnected or "
                               "invalid prompt response type")
        return "\n".join(res)

    def get_callable_tools(self) -> dict[str, Callable[..., Any]]:
        """Build Python callable wrappers for all discovered MCP tools.

        Returns:
            Dictionary mapping each tool name to a synchronous Python callable.
        """
        def _make_wrapper(spec: ToolSpec) -> Callable[..., Any]:
            """Create a synchronous callable wrapper for an MCP tool."""

            def _wrapper(*args: Any, **kwargs: Any) -> Any:
                """Bind Python arguments and invoke the MCP tool."""
                tool_args = _bind_tool_arguments(spec.input_schema,
                                                 args, kwargs)
                return self.call_tool(spec.name, tool_args)

            _wrapper.__name__ = spec.name
            _wrapper.__doc__ = spec.description
            return _wrapper

        callables: dict[str, Callable[..., Any]] = {
            tool.name: _make_wrapper(tool) for tool in self.tools}
        if self.resources:
            if "read_resource" not in callables:
                callables["read_resource"] = self.read_resource
            if "list_resources" not in callables:
                callables["list_resources"] = lambda: list(self.resources)
        if self.prompts:
            if "get_prompt" not in callables:
                callables["get_prompt"] = self.get_prompt
            if "list_prompts" not in callables:
                callables["list_prompts"] = lambda: list(self.prompts)
        return callables
