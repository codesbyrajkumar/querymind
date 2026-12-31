from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

ProviderName = Literal["gemini", "groq"]


class ProviderError(RuntimeError):
    def __init__(
        self,
        message: str,
        provider: str,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code


class ProviderConfigError(ProviderError):
    pass


class RateLimitError(ProviderError):
    pass


class ProviderUnavailableError(ProviderError):
    pass


@dataclass(frozen=True)
class LLMResponse:
    provider: str
    model: str
    raw_text: str
    latency_ms: float
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class BaseLLMProvider(ABC):
    def __init__(
        self,
        name: ProviderName,
        api_key: str,
        model: str,
        timeout_seconds: float,
        max_retries: int,
    ) -> None:
        self.name = name
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.model)

    def sanitize_error(self, text: str) -> str:
        sanitized = text.strip()
        if self.api_key and len(self.api_key) >= 6:
            sanitized = sanitized.replace(self.api_key, "[REDACTED]")
        return sanitized[:280]

    @abstractmethod
    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        raise NotImplementedError