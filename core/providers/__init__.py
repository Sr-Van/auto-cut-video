"""Subpacote de provedores de IA (Strategy + Factory)."""

from core.providers.base import (
    APIHTTPError,
    BaseAIProvider,
    KeyTarget,
    extract_json,
    get_http_client,
    is_reasoning_unsupported,
    is_schema_unsupported,
    status_code_from_exc,
)
from core.providers.factory import (
    add_local_target,
    check_api_key,
    detect_provider_and_key,
    get_provider,
    list_available_models,
    local_target,
    resolve_targets,
)
from core.providers.gemini_provider import GeminiProvider
from core.providers.groq_provider import GroqProvider
from core.providers.ollama_provider import OllamaProvider
from core.providers.opencode_provider import OpenCodeProvider, check_opencode
from core.providers.openai_provider import (
    CerebrasProvider,
    DeepSeekProvider,
    MistralProvider,
    OpenAIProvider,
    OpenRouterProvider,
    get_openrouter_models,
    reset_openrouter_cache,
)

__all__ = [
    "APIHTTPError",
    "BaseAIProvider",
    "CerebrasProvider",
    "DeepSeekProvider",
    "GeminiProvider",
    "GroqProvider",
    "KeyTarget",
    "MistralProvider",
    "OllamaProvider",
    "OpenAIProvider",
    "OpenCodeProvider",
    "OpenRouterProvider",
    "add_local_target",
    "check_api_key",
    "check_opencode",
    "detect_provider_and_key",
    "extract_json",
    "get_http_client",
    "get_openrouter_models",
    "get_provider",
    "is_reasoning_unsupported",
    "is_schema_unsupported",
    "list_available_models",
    "local_target",
    "reset_openrouter_cache",
    "resolve_targets",
    "status_code_from_exc",
]

