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
    # À implémenter :
    # Parcourir les patterns d'authorized_imports.
    # Si le pattern se termine par '.*' (ex. 'math.*') :
    #   vérifier si module_name commence par le préfixe (ex. 'math.')
    # Sinon :
    #   vérifier l'égalité stricte ou fnmatch


def is_path_allowed(target_path: str, allowed_directories: list[str]) -> bool:
    """Check if a filesystem path is within the allowed directories whitelist.

    Args:
        target_path: Path requested for filesystem access.
        allowed_directories: List of directory paths permitted for access.

    Returns:
        True if target_path resolves inside an allowed directory,
        False otherwise.
    """
    # À implémenter :
    # Résoudre target_path en chemin absolu (Path(target_path).resolve())
    # Vérifier s'il est relatif à l'un des allowed_directories résolus


def apply_memory_limit(max_memory_mb: int) -> None:
    """Apply process-level virtual memory limit using POSIX resource limits.

    Args:
        max_memory_mb: Maximum memory allowed in megabytes.
    """
    # À implémenter :
    # Convertir max_memory_mb en octets (max_memory_mb * 1024 * 1024)
    # Appliquer resource.setrlimit(resource.RLIMIT_AS, (bytes_limit, bytes_limit))


def disable_network() -> None:
    """Disable all network socket creation by patching the socket module."""
    # À implémenter :
    # Définir une fonction qui lève PermissionError("Network access is disabled")
    # et l'assigner à socket.socket (ainsi que socket.create_connection)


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
    # À implémenter :
    # 1. Copier builtins.__dict__
    # 2. Remplacer '__import__' par un wrapper qui appelle is_import_allowed
    #    et lève ImportError si non autorisé
    # 3. Remplacer 'open' par un wrapper qui appelle is_path_allowed
    #    et lève PermissionError si non autorisé
    # 4. Supprimer ou neutraliser les builtins dangereux ('breakpoint', etc.)
