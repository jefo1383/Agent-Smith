"""Command-line interface and interactive REPL for the Agent Smith sandbox.

Supports loading custom SandboxConfig JSON files, connecting to external MCP
servers over stdio or HTTP (wired in MCP integration), and running Python
statements interactively.
"""

from pathlib import Path
from typing import Optional, Any, Callable
from pydantic import ValidationError
from contextlib import ExitStack
import argparse
import codeop
import sys

from src.models import SandboxConfig
from src.sandbox.manager import SandboxManager, SandboxResult
from src.mcp_client.client import MCPClient


def load_config(config_path: Optional[str]) -> SandboxConfig:
    """Load SandboxConfig from a JSON file or return default configuration.

    Args:
        config_path: Optional path to a JSON configuration file.

    Returns:
        Validated SandboxConfig instance.
    """
    if not config_path:
        return SandboxConfig()
    config_text = Path(config_path).read_text(encoding="utf-8")
    return SandboxConfig.model_validate_json(config_text)


def _format_result(result: SandboxResult) -> str:
    """Format a SandboxResult into human-readable console output.

    Args:
        result: Outcome of executing code in the sandbox.

    Returns:
        Combined output string ready to print in the REPL.
    """
    res = ""
    if result.stdout:
        res += f"[stdout]: {result.stdout}\n"
    if result.stderr:
        res += f"[stderr]: {result.stderr}\n"
    if result.return_value:
        res += f"[return_value]: {result.return_value}\n"
    if result.error:
        res += f"[error]: {result.error}\n"
    if result.final_answer:
        res += f"[final_answer]: {result.final_answer}\n"
    if res:
        res = "Result:\n" + res
    return res


def run_repl(manager: SandboxManager,
             mcp_client: Optional[MCPClient] = None) -> None:
    """Run an interactive read-eval-print loop inside the sandbox.

    Exits cleanly on 'exit', 'quit', or EOF (Ctrl+D).

    Args:
        manager: Active SandboxManager instance.
        mcp_client: Active MCPClient instance.
    """
    print("==============================")
    print("REPL MODE:")
    print(f"Allowed directories: {manager.config.allowed_directories}")
    print(f"Authorized imports: {manager.config.authorized_imports}")
    if mcp_client:
        print([t.name for t in mcp_client.tools])
    print(f"Max execution time: "
          f"{manager.config.max_execution_time_seconds} s")
    print(f"Max memory: {manager.config.max_memory_mb} MB")
    print("Commands: 'exit', 'quit' or Ctrl+D to exit")
    print("==============================")
    buffer: list[str] = []

    while True:
        try:
            line = input("... " if buffer else ">>> ")
            if (not buffer and line.strip() in
                    {"exit", "exit()", "quit", "quit()"}):
                break
            if not buffer and not line.strip():
                continue
            buffer.append(line)
            if not codeop.compile_command("\n".join(buffer)):
                continue
            else:
                res = _format_result(manager.execute("\n".join(buffer)))
                if res:
                    print(res)
                buffer = []
        except EOFError:
            print("")
            break
        except KeyboardInterrupt:
            print("\nKeyboardInterrupt")
            buffer = []
            continue
        except (SyntaxError, RuntimeError) as e:
            print(f"\n{e}")
            buffer = []


def main(argv: Optional[list[str]] = None) -> None:
    """CLI entry point for the `uv run sandbox` command.

    Args:
        argv: Optional argument list for programmatic testing.
    """
    try:
        parser = argparse.ArgumentParser()
        parser.add_argument("config_file", nargs="?", default=None)
        parser.add_argument("--mcp-stdio")
        parser.add_argument("--mcp-server")
        args = parser.parse_args(argv)
        config = load_config(args.config_file)
        with ExitStack() as stack:
            mcp_client: Optional[MCPClient] = None
            tools: dict[str, Callable[..., Any]] = {}
            if args.mcp_stdio or args.mcp_server:
                mcp_client = stack.enter_context(
                    MCPClient(
                        stdio_command=args.mcp_stdio,
                        server_url=args.mcp_server
                    )
                )
                tools = mcp_client.get_callable_tools()
            manager = stack.enter_context(
                SandboxManager(config, tools=tools)
            )
            run_repl(manager, mcp_client=mcp_client)
    except (OSError, ValidationError, argparse.ArgumentError, ValueError,
            RuntimeError, TimeoutError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
