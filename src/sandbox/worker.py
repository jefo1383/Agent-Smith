"""Isolated worker process for executing LLM-generated Python code.

This module runs inside a dedicated child process, enforcing memory limits,
network isolation, restricted builtins, and communicating with the parent
sandbox manager over a multiprocessing Pipe.
"""

from contextlib import redirect_stderr, redirect_stdout
from multiprocessing.connection import Connection
from typing import Any, Callable, Optional
import ast
import io
import traceback
from src.sandbox.security import (FinalAnswerSignal, apply_memory_limit,
                                  disable_network, get_safe_builtins)


def _make_tool_proxy(tool_name: str, conn: Connection) -> Callable[..., Any]:
    """Create a callable proxy forwarding MCP tool calls to the parent.

    Args:
        tool_name: Name of the MCP tool exposed in the sandbox namespace.
        conn: Duplex pipe connection to the parent sandbox manager.

    Returns:
        A function forwarding positional and keyword arguments over IPC.
    """
    def _proxy(*args: Any, **kwargs: Any) -> Any:
        conn.send(
            {"type": "tool_call", "name": tool_name,
             "args": args, "kwargs": kwargs})
        response = conn.recv()
        if response.get("error") is not None:
            raise RuntimeError(response["error"])
        return response.get("result")
    return _proxy


def _execute_code(code: str, namespace: dict[str, Any]) -> dict[str, Any]:
    """Execute Python code in a persistent namespace with output capture.

    Supports REPL-style evaluation of a trailing expression via AST parsing
    and captures FinalAnswerSignal or runtime errors cleanly.

    Args:
        code: Python source code to execute.
        namespace: Persistent execution globals dictionary.

    Returns:
        Dictionary containing stdout, stderr, return_value, final_answer,
        and error.
    """
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    return_value: Optional[str] = None
    final_answer: Optional[str] = None
    error: Optional[str] = None
    try:
        with redirect_stderr(stderr_buf), redirect_stdout(stdout_buf):
            tree = ast.parse(code, filename="<sandbox>", mode="exec")
            if tree.body:
                if isinstance(tree.body[-1], ast.Expr):
                    if tree.body[:-1]:
                        node = ast.Module(body=tree.body[:-1], type_ignores=[])
                        prefix = ast.fix_missing_locations(node)
                        exec(compile(prefix, "<sandbox>", "exec"), namespace)
                    val = ast.Expression(tree.body[-1].value)
                    last = ast.fix_missing_locations(val)
                    res_eval = eval(compile(last, "<sandbox>", "eval"),
                                    namespace)
                    if res_eval is not None:
                        return_value = repr(res_eval)
                else:
                    exec(compile(tree, "<sandbox>", "exec"), namespace)
    except FinalAnswerSignal as sig:
        final_answer = sig.answer
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception:
        error = traceback.format_exc()
    return {"stdout": stdout_buf.getvalue(), "stderr": stderr_buf.getvalue(),
            "return_value": return_value, "final_answer": final_answer,
            "error": error}


def worker_loop(
    conn: Connection,
    authorized_imports: list[str],
    allowed_directories: list[str],
    max_memory_mb: int,
    tool_names: list[str],
) -> None:
    """Entry point for the sandboxed worker child process.

    Applies OS-level memory and network restrictions, initializes the safe
    execution namespace, and processes execution requests until stopped.

    Args:
        conn: Child end of the multiprocessing Pipe.
        authorized_imports: Allowed module name patterns.
        allowed_directories: Allowed filesystem directory paths.
        max_memory_mb: Virtual memory limit in megabytes.
        tool_names: List of MCP tool names to inject as proxies.
    """
    def _final_answer(answer: Any) -> None:
        raise FinalAnswerSignal(answer if isinstance(answer, str) else
                                str(answer))

    safe_builtins = get_safe_builtins(authorized_imports, allowed_directories)
    namespace: dict[str, Any] = {
        "__builtins__": safe_builtins, "__name__": "__sandbox__",
        "final_answer": _final_answer
    }
    for tool in tool_names:
        namespace[tool] = _make_tool_proxy(tool, conn)
    apply_memory_limit(max_memory_mb)
    disable_network()
    try:
        while True:
            msg = conn.recv()
            if msg.get("type") == "stop":
                break
            if msg.get("type") == "exec":
                res = _execute_code(msg["code"], namespace)
                res["type"] = "result"
                conn.send(res)
    except EOFError:
        return
    except (KeyboardInterrupt, SystemExit) as exc:
        try:
            conn.send(
                {
                    "type": "control_exception",
                    "exc_type": type(exc).__name__,
                    "code": exc.code if isinstance(exc, SystemExit) else None
                }
            )
        except (BrokenPipeError, OSError):
            pass
        finally:
            raise
    finally:
        conn.close()
