"""Model provider adapter interface and OpenAI-compatible implementation.

Separates provider configuration, request construction, response parsing,
and error handling from FastAPI route handlers and local static analyzers.
"""

from __future__ import annotations

import inspect
import os
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Optional

import httpx

DEFAULT_SYSTEM_PROMPT = (
    "You are DevFabric, a concise, accurate software engineering assistant. "
    "Respond in clear markdown."
)


class ProviderError(Exception):
    """Normalized error raised when a model provider call fails."""

    def __init__(
        self,
        message: str,
        *,
        provider: str = "unknown",
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.cause = cause


@dataclass(frozen=True)
class ProviderConfig:
    """Runtime configuration for an OpenAI-compatible model provider."""

    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    timeout_seconds: float = 20.0
    max_tokens: int = 700
    temperature: float = 0.2

    @classmethod
    def from_env(cls) -> "ProviderConfig":
        """Load provider configuration from environment variables."""
        raw_timeout = os.getenv("OPENAI_TIMEOUT", "20.0").strip()
        try:
            timeout_seconds = float(raw_timeout)
        except ValueError:
            timeout_seconds = 20.0

        return cls(
            api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
            timeout_seconds=timeout_seconds,
        )

    def is_configured(self) -> bool:
        """Return True when required credentials are present."""
        return bool(self.api_key.strip())


@dataclass(frozen=True)
class ProviderResponse:
    """Normalized completion result returned by a model provider."""

    content: str
    provider: str
    model: str


class ModelProvider(ABC):
    """Abstract adapter interface for optional LLM providers."""

    provider_name: str = "custom"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider has the configuration needed to run."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Return the active model identifier for metadata reporting."""

    @abstractmethod
    def build_request(
        self, prompt: str, system_prompt: str = DEFAULT_SYSTEM_PROMPT, model: Optional[str] = None
    ) -> dict[str, Any]:
        """Construct the provider-specific request payload."""

    @abstractmethod
    def parse_response(self, payload: Any) -> str:
        """Extract and validate completion text from a raw provider payload."""

    @abstractmethod
    def complete(
        self, prompt: str, system_prompt: str = DEFAULT_SYSTEM_PROMPT, model: Optional[str] = None
    ) -> ProviderResponse:
        """Execute a completion request or raise ProviderError on failure."""

    def list_models(self) -> list[str]:
        """Return model identifiers offered by this provider.

        Default implementation reports only the configured model; providers
        with a models endpoint should override.
        """
        return [self.model_name] if self.is_configured() else []

    def try_complete(
        self,
        prompt: str,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        model: Optional[str] = None,
    ) -> tuple[Optional[ProviderResponse], Optional[str]]:
        """Invoke the provider safely for optional fallback workflows.

        Returns ``(ProviderResponse, None)`` on success, ``(None, None)`` when
        the provider is not configured, or ``(None, error_message)`` on failure.
        """
        if not self.is_configured():
            return None, None

        try:
            return _complete_with_model(self, prompt, system_prompt, model), None
        except ProviderError as exc:
            return None, str(exc)


def _complete_with_model(
    provider: "ModelProvider", prompt: str, system_prompt: str, model: Optional[str]
) -> ProviderResponse:
    """Call ``complete`` passing ``model`` only if the implementation accepts it."""
    if "model" in inspect.signature(provider.complete).parameters:
        return provider.complete(prompt, system_prompt=system_prompt, model=model)
    return provider.complete(prompt, system_prompt=system_prompt)


class OpenAICompatibleProvider(ModelProvider):
    """Adapter for OpenAI Chat Completions API and compatible services."""

    provider_name = "openai-compatible"

    def __init__(self, config: Optional[ProviderConfig] = None) -> None:
        self.config = config if config is not None else ProviderConfig.from_env()

    def is_configured(self) -> bool:
        return self.config.is_configured()

    @property
    def model_name(self) -> str:
        return self.config.model

    def build_endpoint(self) -> str:
        """Return the chat completions endpoint URL."""
        base = self.config.base_url.rstrip("/")
        return f"{base}/chat/completions"

    def build_headers(self) -> dict[str, str]:
        """Construct HTTP headers for the request."""
        return {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }

    def build_request(
        self, prompt: str, system_prompt: str = DEFAULT_SYSTEM_PROMPT, model: Optional[str] = None
    ) -> dict[str, Any]:
        """Construct an OpenAI-compatible chat completions request body."""
        return {
            "model": model or self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": self.config.max_tokens,
            "temperature": self.config.temperature,
        }

    def parse_response(self, payload: Any) -> str:
        """Extract assistant message content or raise ProviderError on malformed output."""
        if not isinstance(payload, dict):
            raise ProviderError(
                "Malformed provider response: expected a JSON object.",
                provider=self.provider_name,
            )

        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderError(
                "Malformed provider response: missing non-empty 'choices' list.",
                provider=self.provider_name,
            )

        first_choice = choices[0]
        if not isinstance(first_choice, dict):
            raise ProviderError(
                "Malformed provider response: choice entry must be an object.",
                provider=self.provider_name,
            )

        message = first_choice.get("message")
        if not isinstance(message, dict):
            raise ProviderError(
                "Malformed provider response: missing 'message' object.",
                provider=self.provider_name,
            )

        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(
                "Malformed provider response: missing non-empty message 'content'.",
                provider=self.provider_name,
            )

        return content.strip()

    def fetch_models(self) -> list[str]:
        """Fetch model identifiers from the provider's ``GET /models`` endpoint.

        Raises ProviderError on any transport/HTTP/shape failure.
        """
        if not self.is_configured():
            raise ProviderError(
                "Provider is not configured: missing API key.",
                provider=self.provider_name,
            )
        try:
            response = httpx.get(
                f"{self.config.base_url.rstrip('/')}/models",
                headers=self.build_headers(),
                timeout=self.config.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Provider models request failed: {exc}",
                provider=self.provider_name,
                cause=exc,
            ) from exc
        except ValueError as exc:
            raise ProviderError(
                "Provider returned invalid JSON.",
                provider=self.provider_name,
                cause=exc,
            ) from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ProviderError(
                "Malformed provider response: expected a 'data' list.",
                provider=self.provider_name,
            )
        ids: list[str] = []
        for entry in payload["data"]:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"].strip():
                if entry["id"] not in ids:
                    ids.append(entry["id"])
        return ids

    def list_models(self) -> list[str]:
        """Live model list with this provider's default model first; falls back to it on failure."""
        if not self.is_configured():
            return []
        try:
            ids = self.fetch_models()
        except ProviderError:
            return [self.model_name]
        return [self.model_name] + [m for m in ids if m != self.model_name]

    def complete(
        self, prompt: str, system_prompt: str = DEFAULT_SYSTEM_PROMPT, model: Optional[str] = None
    ) -> ProviderResponse:
        """Send a chat completion request to the configured OpenAI-compatible endpoint."""
        if not self.is_configured():
            raise ProviderError(
                "Provider is not configured: missing API key.",
                provider=self.provider_name,
            )

        effective_model = model or self.config.model
        try:
            response = httpx.post(
                self.build_endpoint(),
                headers=self.build_headers(),
                json=self.build_request(prompt, system_prompt=system_prompt, model=effective_model),
                timeout=self.config.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"Provider request timed out after {self.config.timeout_seconds}s.",
                provider=self.provider_name,
                cause=exc,
            ) from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            raise ProviderError(
                f"Provider returned HTTP {status}.",
                provider=self.provider_name,
                cause=exc,
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Provider transport error: {exc}",
                provider=self.provider_name,
                cause=exc,
            ) from exc
        except ValueError as exc:
            raise ProviderError(
                f"Provider returned invalid JSON: {exc}",
                provider=self.provider_name,
                cause=exc,
            ) from exc

        content = self.parse_response(payload)
        return ProviderResponse(
            content=content,
            provider=self.provider_name,
            model=effective_model,
        )


MODELS_CACHE_TTL_SECONDS = 60.0
_models_cache: dict[str, tuple[float, tuple[str, ...]]] = {}


def list_provider_models(config: Optional[ProviderConfig] = None) -> tuple[list[str], bool]:
    """Return ``(models, live)`` for the configured OpenAI-compatible provider.

    Successful live fetches are cached for ``MODELS_CACHE_TTL_SECONDS`` per
    base URL. When no key is configured or the fetch fails, returns
    ``([default_model], False)`` so callers can degrade gracefully and skip
    allowlist validation against an unverified list.
    """
    cfg = config if config is not None else ProviderConfig.from_env()
    if not cfg.is_configured():
        return [cfg.model], False
    key = cfg.base_url
    now = time.monotonic()
    cached = _models_cache.get(key)
    if cached is not None and now - cached[0] < MODELS_CACHE_TTL_SECONDS:
        return list(cached[1]), True
    try:
        ids = OpenAICompatibleProvider(cfg).fetch_models()
    except ProviderError:
        return [cfg.model], False
    models = [cfg.model] + [m for m in ids if m != cfg.model]
    _models_cache[key] = (now, tuple(models))
    return models, True


_PROVIDER_REGISTRY: dict[str, Callable[[], ModelProvider]] = {
    "openai-compatible": OpenAICompatibleProvider,
}


def register_provider(name: str, factory: Callable[[], ModelProvider]) -> None:
    """Register a ModelProvider factory under a normalized name."""
    normalized = name.strip().lower()
    if not normalized:
        raise ValueError("Provider name must not be empty.")
    _PROVIDER_REGISTRY[normalized] = factory


def get_model_provider(provider_name: Optional[str] = None) -> ModelProvider:
    """Resolve the active ModelProvider from an explicit name or DEVFABRIC_PROVIDER."""
    selected = (provider_name or os.getenv("DEVFABRIC_PROVIDER", "openai-compatible")).strip().lower()
    factory = _PROVIDER_REGISTRY.get(selected)
    if factory is None:
        supported = ", ".join(sorted(_PROVIDER_REGISTRY))
        raise ProviderError(
            f"Unsupported model provider '{selected}'. Registered providers: {supported}.",
            provider=selected or "unknown",
        )
    return factory()
