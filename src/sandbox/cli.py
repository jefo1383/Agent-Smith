"""Command-line interface and interactive REPL for the Agent Smith sandbox.

Supports loading custom SandboxConfig JSON files, connecting to external MCP
servers over stdio or HTTP (wired in MCP integration), and running Python
statements interactively.
"""

from pathlib import Path
from typing import Optional
from pydantic import ValidationError
import argparse
import codeop
import sys

from src.models import SandboxConfig
from src.sandbox.manager import SandboxManager, SandboxResult


def load_config(config_path: Optional[str]) -> SandboxConfig:
    """Load SandboxConfig from a JSON file or return default configuration.

    Args:
        config_path: Optional path to a JSON configuration file.

    Returns:
        Validated SandboxConfig instance.
    """
    if not config_path:
        return SandboxConfig()
    try:
        config_text = Path(config_path).read_text(encoding="utf-8")
        return SandboxConfig.model_validate_json(config_text)
    except (FileNotFoundError, OSError, ValidationError) as e:
        print(f"Error({config_path}): {e}\n", file=sys.stderr)
        sys.exit(1)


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
        res += "Result:\n"
    return res


def run_repl(manager: SandboxManager) -> None:
    """Run an interactive read-eval-print loop inside the sandbox.

    Exits cleanly on 'exit', 'quit', or EOF (Ctrl+D).

    Args:
        manager: Active SandboxManager instance.
    """
    print("==============================")
    print(f"Allowed directories:\n{manager.config.allowed_directories}")
    print(f"Authorized imports:\n{manager.config.authorized_imports}")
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
            if line:
                buffer.append(line)
                if not codeop.compile_command("\n".join(buffer)):
                    continue
                else:
                    print(_format_result(manager.execute("\n".join(buffer))))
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
    # À implémenter :
    # 1. Parser `config_file` (nargs="?", default=None), `--mcp-stdio`, `--mcp-server`
    # 2. Charger config = load_config(args.config_file)
    # 3. Gérer proprement les erreurs de config (message sur stderr + sys.exit(1))
    # 4. Ouvrir `with SandboxManager(config) as manager:` et appeler `run_repl(manager)`
    
