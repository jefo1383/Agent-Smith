"""Security policy enforcement for the sandboxed execution environment.

This module provides validation and restriction functions for imports,
filesystem access, memory limits, and network blocking using Python's
standard library.
"""

from pathlib import Path
from typing import Any, Callable
import fnmatch
import os
import resource
import socket
import sys
import builtins


class FinalAnswerSignal(Exception):
    """Exception raised by final_answer to terminate the sandbox loop.

    Attributes:
        answer: The final solution string submitted by the agent.
    """

    def __init__(self, answer: str) -> None:
        """Initialize the signal with the submitted answer."""
        super().__init__(answer)
        self.answer = answer


def is_import_allowed(module_name: str, authorized_imports: list[str]) -> bool:
    """Check if a module is in the authorized imports whitelist.

    Handles exact matches as well as wildcard
    submodule patterns (e.g., 'math.*').

    Args:
        module_name: Full name of the module to import.
        authorized_imports: List of allowed module name patterns.

    Returns:
        True if the import is permitted, False otherwise.
    """
    for mod in authorized_imports:
        if mod.endswith(".*"):
            if module_name.startswith(mod[:-1]):
                return True
        else:
            if fnmatch.fnmatch(module_name, mod):
                return True
    return False


def is_path_allowed(target_path: str, allowed_directories: list[str]) -> bool:
    """Check if a filesystem path is within the allowed directories whitelist.

    Args:
        target_path: Path requested for filesystem access.
        allowed_directories: List of directory paths permitted for access.

    Returns:
        True if target_path resolves inside an allowed directory,
        False otherwise.
    """
    try:
        target = Path(target_path).resolve()
        for path in allowed_directories:
            if target.is_relative_to(Path(path).resolve()):
                return True
        return False
    except (OSError, ValueError):
        return False


def apply_memory_limit(max_memory_mb: int) -> None:
    """Apply process-level virtual memory limit using POSIX resource limits.

    Args:
        max_memory_mb: Maximum memory allowed in megabytes.
    """
    bytes_limit = max_memory_mb * 1024 * 1024
    cur_limit = resource.getrlimit(resource.RLIMIT_AS)
    if cur_limit[1] != resource.RLIM_INFINITY:
        bytes_limit = min(bytes_limit, cur_limit[1])
    resource.setrlimit(resource.RLIMIT_AS, (bytes_limit, bytes_limit))


def disable_network() -> None:
    """Disable all network socket creation by patching the socket module."""
    def _blocked_network(*args: Any, **kwargs: Any) -> Any:
        raise PermissionError("Network access is disabled in the sandbox")

    def _network_audit_hook(event: str, args: tuple[Any, ...]) -> None:
        """Block network-related audit events inside the sandbox."""
        denied_actions: list[str] = [
            "socket.__new__", "socket.connect", "socket.bind",
            "socket.listen", "socket.sendto", "socket.sendmsg",
            "socket.getaddrinfo"
        ]
        if event in denied_actions:
            raise PermissionError("Network actions disabled in the sandbox")

    # socket.socket = _blocked_network (equivalence pour mypy):
    setattr(socket, "socket", _blocked_network)
    socket.create_connection = _blocked_network
    sys.addaudithook(_network_audit_hook)


def get_safe_builtins(
    authorized_imports: list[str],
    allowed_directories: list[str],
) -> dict[str, Any]:
    """Build a restricted builtins dictionary with security hooks.

    Overrides __import__ to check against authorized_imports and 'open'
    to restrict access to allowed_directories. Removes dangerous builtins.

    Args:
        authorized_imports: Whitelist of allowed module patterns.
        allowed_directories: Whitelist of accessible directories.

    Returns:
        A dictionary suitable for use as __builtins__ in
        an execution namespace.
    """
    def _make_blocked_builtin(name: str) -> Callable[..., Any]:
        def _blocked(*args: Any, **kwargs: Any) -> Any:
            raise PermissionError(f"Builtin {name} disabled in the sandbox")
        return _blocked

    def _safe_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(file, int):
            raise PermissionError(f"Access to '{file}' is denied: "
                                  "outside allowed directories")
        file_path = os.fsdecode(os.fspath(file))
        if not is_path_allowed(file_path, allowed_directories):
            raise PermissionError(f"Access to '{file_path}' is denied: "
                                  "outside allowed directories")
        else:
            return builtins.open(file_path, *args, **kwargs)

    def _safe_import(
            name: str, globals: Any = None, locals: Any = None,
            fromlist: Any = (), level: int = 0) -> Any:
        if level != 0:
            raise ImportError(
                f"Import of '{name}' is not allowed in the sandbox")
        if not is_import_allowed(name, authorized_imports):
            if not fromlist or "*" in fromlist:
                raise ImportError(f"Import of '{name}' is not allowed "
                                  "in the sandbox")
            else:
                for sub in fromlist:
                    if not is_import_allowed(f"{name}.{sub}",
                                             authorized_imports):
                        raise ImportError(
                            f"Import of '{name}' is not allowed "
                            "in the sandbox")
        return builtins.__import__(name, globals, locals, fromlist, level)

    builtins_cpy = builtins.__dict__.copy()
    denied_builtins = [
        "eval", "exec", "compile", "breakpoint", "input", "help", "exit",
        "quit", "memoryview"
    ]
    for b in denied_builtins:
        builtins_cpy[b] = _make_blocked_builtin(b)
    builtins_cpy["open"] = _safe_open
    builtins_cpy["__import__"] = _safe_import
    return builtins_cpy
