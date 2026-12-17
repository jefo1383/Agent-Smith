"""Parent-side manager supervising the isolated sandbox worker process.

Handles worker lifecycle (spawn, restart, teardown), hard execution timeouts
isolated from MCP tool latency, IPC tool call routing, and clean cleanup.
"""

from dataclasses import dataclass
from multiprocessing.connection import Connection
from multiprocessing.context import SpawnProcess
from typing import Any, Callable, Optional
import multiprocessing
import time

from src.models import SandboxConfig
from src.sandbox.worker import worker_loop


@dataclass
class SandboxResult:
    """Structured result returned by a single sandbox code execution.

    Attributes:
        stdout: Captured standard output from the sandbox.
        stderr: Captured standard error from the sandbox.
        return_value: String representation of trailing expression if any.
        final_answer: Submitted final answer if final_answer() was called.
        error: Exception traceback or system failure message if any.
        timed_out: True if execution was terminated due to timeout.
    """

    stdout: str = ""
    stderr: str = ""
    return_value: Optional[str] = None
    final_answer: Optional[str] = None
    error: Optional[str] = None
    timed_out: bool = False


class SandboxManager:
    """Manages a persistent sandboxed worker subprocess over a duplex Pipe.

    Attributes:
        config: Security and resource limits for sandbox execution.
    """

    def __init__(
        self,
        config: Optional[SandboxConfig] = None,
        tools: Optional[dict[str, Callable[..., Any]]] = None,
        max_output_chars: int = 20000
    ) -> None:
        """Initialize the manager without starting the worker yet.

        Args:
            config: Sandbox limits configuration (uses defaults if None).
            tools: Mapping of tool names to host-side callables.
            max_output_chars: Maximum number of characters for the result.
        """
        self.config = config if config is not None else SandboxConfig()
        self._tools: dict[str, Callable[..., Any]] = (
            dict(tools) if tools is not None else {})
        self._ctx = multiprocessing.get_context("spawn")
        self._process: Optional[SpawnProcess] = None
        self._conn: Optional[Connection] = None
        self._max_output_chars: int = max_output_chars

    def _truncate(self, text: str) -> str:
        """Truncate text exceeding max_output_chars with an explicit notice.

        Args:
            text: Output string to check against the size limit.

        Returns:
            Original text or truncated text with a notice suffix.
        """
        if len(text) > self._max_output_chars:
            return (text[:self._max_output_chars] +
                    f"\n[Output truncated: showed {self._max_output_chars} of "
                    f"{len(text)} characters]")
        return text

    def __enter__(self) -> "SandboxManager":
        """Start the sandbox worker upon entering a context manager."""
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Ensure the sandbox worker is stopped when leaving the context."""
        self.stop()

    def start(self) -> None:
        """Spawn the isolated worker subprocess and establish IPC pipe."""
        if (isinstance(self._process, SpawnProcess) and
                self._process.is_alive()):
            return
        parent_conn, child_conn = self._ctx.Pipe()
        self._process = self._ctx.Process(
            target=worker_loop, args=(
                child_conn,
                self.config.authorized_imports,
                self.config.allowed_directories,
                self.config.max_memory_mb,
                list(self._tools.keys())
            )
        )
        self._process.start()
        child_conn.close()
        self._conn = parent_conn

    def stop(self) -> None:
        """Shut down the worker process or kill it if unresponsive."""
        if self._conn:
            try:
                self._conn.send({"type": "stop"})
            except (BrokenPipeError, OSError):
                pass
            finally:
                self._conn.close()
        if (isinstance(self._process, SpawnProcess) and
                self._process.is_alive()):
            self._process.join(timeout=2.0)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(1.0)
            if self._process.is_alive():
                self._process.kill()
                self._process.join(1.0)
        self._process = None
        self._conn = None

    def restart(self) -> None:
        """Terminate the current worker and start a fresh one."""
        self.stop()
        self.start()

    def set_tools(self, tools: dict[str, Callable[..., Any]]) -> None:
        """Update exposed tools and restart the worker to inject new proxies.

        Args:
            tools: New mapping of tool names to host-side callables.
        """
        self._tools = tools.copy()
        if (isinstance(self._process, SpawnProcess) and
                self._process.is_alive()):
            self.restart()

    def _dispatch_tool_call(self, msg: dict[str, Any]) -> dict[str, Any]:
        """Execute a tool call requested by the worker in the parent process.

        Args:
            msg: IPC payload containing 'name', 'args', and 'kwargs'.

        Returns:
            IPC response dictionary with 'type', 'result', and 'error'.
        """
        tool_name = msg.get("name")
        args = msg.get("args") or ()
        kwargs = msg.get("kwargs") or {}
        tool_fn = (self._tools.get(tool_name) if
                   isinstance(tool_name, str) else None)
        if tool_fn is None:
            return {"type": "tool_result", "result": None,
                    "error": "tool name unknown"}
        try:
            return {"type": "tool_result", "result": tool_fn(*args, **kwargs),
                    "error": None}
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception as e:
            return {"type": "tool_result", "result": None,
                    "error": f"{type(e).__name__}: {e}"}

    def execute(self, code: str) -> SandboxResult:
        """Execute Python code in the sandbox with hard timeout enforcement.

        Args:
            code: Python source code to execute.

        Returns:
            SandboxResult with captured outputs, final answer, or error info.
        """
        if (self._conn is None or self._process is None or not
                self._process.is_alive()):
            self.restart()
        if (self._conn is None or self._process is None or
                not self._process.is_alive()):
            raise RuntimeError("Sandbox worker failed to start")
        self._conn.send({"type": "exec", "code": code})
        remaining = float(self.config.max_execution_time_seconds)
        try:
            while remaining > 0:
                start_wait = time.monotonic()
                ready = self._conn.poll(remaining)
                remaining -= (time.monotonic() - start_wait)
                if not ready:
                    break
                msg: dict[str, Any] = self._conn.recv()
                if msg.get("type") == "tool_call":
                    self._conn.send(self._dispatch_tool_call(msg))
                    continue
                if msg.get("type") == "result":
                    return SandboxResult(
                        stdout=self._truncate(msg.get("stdout", "")),
                        stderr=self._truncate(msg.get("stderr", "")),
                        return_value=(self._truncate(
                            msg.get("return_value", "")) if
                            msg.get("return_value") else None),
                        final_answer=msg.get("final_answer", None),
                        error=(self._truncate(msg.get("error", "")) if
                               msg.get("error") else None)
                    )
                if msg.get("type") == "control_exception":
                    self.stop()
                    if msg.get("exc_type") == "KeyboardInterrupt":
                        raise KeyboardInterrupt()
                    else:
                        raise SystemExit(msg.get("code"))
                else:
                    raise RuntimeError(
                        f"'type' {msg.get('type', '')} is not valid")
            self.restart()
            return SandboxResult(
                timed_out=True,
                error=(f"Timeout {self.config.max_execution_time_seconds}s"
                       " ! Worker has been restarted and the sandbox variables"
                       " have been reset.")
            )
        except (EOFError, BrokenPipeError):
            exitcode = self._process.exitcode if self._process else None
            self.restart()
            return SandboxResult(
                error=f"Exitcode = {exitcode}. Worker has been restarted and "
                "the sandbox variables have been reset."
            )
        except (KeyboardInterrupt, SystemExit):
            self.stop()
            raise
