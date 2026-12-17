"""API key resolution and round-robin token rotation for LLM providers.

Loads API keys exclusively from environment variables or .env files
and rotates keys automatically when rate limits or quota errors occur.
"""

from typing import Optional
import os

from dotenv import load_dotenv


# Correspondance entre sous-chaîne d'URL de provider et noms de variables d'env
PROVIDER_ENV_MAP: dict[str, tuple[str, ...]] = {
    "openrouter.ai": ("OPENROUTER_API_KEYS", "OPENROUTER_API_KEY"),
    "mistral.ai": ("MISTRAL_API_KEYS", "MISTRAL_API_KEY"),
    "aistudio.google.com": (
        "GEMINI_API_KEYS", "GEMINI_API_KEY", "GOOGLE_API_KEY",
    ),
    "groq.com": ("GROQ_API_KEYS", "GROQ_API_KEY"),
    "together.xyz": ("TOGETHER_API_KEYS", "TOGETHER_API_KEY"),
    "cerebras.ai": ("CEREBRAS_API_KEYS", "CEREBRAS_API_KEY"),
    "deepseek.com": ("DEEPSEEK_API_KEYS", "DEEPSEEK_API_KEY"),
}


def load_api_keys_for_provider(
    provider_url: str,
    env_file: Optional[str] = None,
) -> list[str]:
    """Load one or more API keys from environment variables for a provider URL.

    Supports comma-separated multi-key values and never reads hardcoded keys.

    Args:
        provider_url: Base URL of the LLM API provider.
        env_file: Optional explicit path to a .env file to load first.

    Returns:
        Deduplicated list of non-empty API keys.

    Raises:
        ValueError: If no API key is found for the requested provider.
    """
    # À implémenter :
    # 1. Appeler load_dotenv(env_file) si env_file est donné, sinon load_dotenv()
    # 2. Chercher dans PROVIDER_ENV_MAP quelle entrée correspond à provider_url.lower()
    #    (avec fallback sur ("LLM_API_KEYS", "LLM_API_KEY", "OPENAI_API_KEY"))
    # 3. Pour chaque variable d'env trouvée, découper sur "," puis .strip(),
    #    dédoublonner en gardant l'ordre
    # 4. Si la liste finale est vide -> lever ValueError explicite listant les variables attendues


class KeyRotator:
    """Thread-safe round-robin rotator across multiple API keys.

    Attributes:
        keys: Tuple of configured API keys.
    """

    def __init__(self, keys: list[str]) -> None:
        """Initialize rotator with at least one non-empty API key.

        Args:
            keys: Non-empty list of API keys for a provider.

        Raises:
            ValueError: If keys is empty.
        """
        # Stocker self._keys (tuple[str, ...]) et self._index = 0

    @property
    def count(self) -> int:
        """Return total number of available API keys."""
        # Retourner len(self._keys)

    def current(self) -> str:
        """Return the currently active API key without rotating."""
        # Retourner self._keys[self._index]

    def rotate(self) -> str:
        """Advance to the next API key in round-robin order and return it."""
        # Incrémenter self._index = (self._index + 1) % len(self._keys)
        # et retourner self._keys[self._index]
