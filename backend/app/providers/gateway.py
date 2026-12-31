import json
import re
from functools import lru_cache
from threading import Lock
from typing import Literal, TypeVar

from pydantic import BaseModel, ValidationError

from backend.app.core.config import get_settings
from backend.app.providers.base import (
    BaseLLMProvider,
    LLMResponse,
    ProviderConfigError,
    ProviderError,
    RateLimitError,
)
from backend.app.providers.gemini import GeminiProvider
from backend.app.providers.groq import GroqProvider

T = TypeVar("T", bound=BaseModel)
ProviderMode = Literal["gemini", "groq", "manual"]
FENCE_PATTERN = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def extract_json_object(raw_text: str) -> dict[str, object]:
    text = raw_text.strip()
    if not text:
        raise ValueError("Empty LLM response")
    candidates = [text]
    fenced = FENCE_PATTERN.search(text)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Could not parse a valid JSON object from LLM response")


class AIGateway:
    def __init__(
        self,
        providers: dict[str, BaseLLMProvider],
        primary_provider: ProviderMode = "gemini",
    ) -> None:
        self._providers = providers
        self._primary_provider: ProviderMode = primary_provider
        self._lock = Lock()
        self._stats: dict[str, dict[str, object]] = {
            name: {
                "requests": 0,
                "successes": 0,
                "failures": 0,
                "rate_limits": 0,
                "last_status": "configured" if provider.is_configured else "unconfigured",
                "last_error": None,
            }
            for name, provider in providers.items()
        }
        self._total_requests = 0
        self._total_fallbacks = 0

    @property
    def primary_provider(self) -> ProviderMode:
        with self._lock:
            return self._primary_provider

    def set_primary_provider(self, mode: ProviderMode) -> None:
        with self._lock:
            self._primary_provider = mode

    def set_provider_model(self, name: str, model: str) -> None:
        with self._lock:
            provider = self._providers.get(name)
            if provider is None:
                return
            provider.model = model.strip()
            entry = self._stats[name]
            entry["last_status"] = "configured" if provider.is_configured else "unconfigured"
            entry["last_error"] = None

    def _ordered_providers(self, override: ProviderMode | None = None) -> list[BaseLLMProvider]:
        active_mode = override if override is not None else self.primary_provider
        if active_mode == "manual":
            return []
        order = [active_mode] + [name for name in ("gemini", "groq") if name != active_mode]
        ordered: list[BaseLLMProvider] = []
        for name in order:
            provider = self._providers.get(name)
            if provider is not None and provider.is_configured:
                ordered.append(provider)
        return ordered

    def _record_success(self, name: str) -> None:
        with self._lock:
            entry = self._stats[name]
            entry["requests"] = int(entry["requests"]) + 1
            entry["successes"] = int(entry["successes"]) + 1
            entry["last_status"] = "ok"
            entry["last_error"] = None
            self._total_requests += 1

    def _record_failure(self, name: str, error: Exception, is_rate_limit: bool) -> None:
        with self._lock:
            entry = self._stats[name]
            entry["requests"] = int(entry["requests"]) + 1
            entry["failures"] = int(entry["failures"]) + 1
            if is_rate_limit:
                entry["rate_limits"] = int(entry["rate_limits"]) + 1
            entry["last_status"] = "rate_limited" if is_rate_limit else "error"
            entry["last_error"] = str(error)[:240]
            self._total_requests += 1

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        provider_override: ProviderMode | None = None,
    ) -> tuple[T, LLMResponse]:
        active_mode = provider_override if provider_override is not None else self.primary_provider
        if active_mode == "manual":
            raise ProviderConfigError(
                "AI gateway is in manual SQL mode",
                provider="manual",
            )
        candidates = self._ordered_providers(override=active_mode)
        if not candidates:
            raise ProviderConfigError(
                "No AI provider is fully configured (set API key and model in .env)",
                provider=active_mode,
            )

        errors: list[str] = []
        for idx, provider in enumerate(candidates):
            if idx > 0:
                with self._lock:
                    self._total_fallbacks += 1
            try:
                response = provider.generate_json(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                parsed_dict = extract_json_object(response.raw_text)
                validated = response_model.model_validate(parsed_dict)
                self._record_success(provider.name)
                return validated, response
            except (ProviderError, ValueError, ValidationError) as exc:
                is_rl = isinstance(exc, RateLimitError)
                self._record_failure(provider.name, exc, is_rl)
                errors.append(f"{provider.name}: {exc}")

        raise ProviderError(
            "All configured AI providers failed: " + " | ".join(errors),
            provider=candidates[-1].name,
        )

    def get_status(self) -> dict[str, object]:
        with self._lock:
            provider_states: dict[str, dict[str, object]] = {}
            for name, provider in self._providers.items():
                stats = dict(self._stats[name])
                provider_states[name] = {
                    "key_configured": bool(provider.api_key),
                    "model": provider.model or None,
                    "configured": provider.is_configured,
                    "healthy": stats["last_status"] in {"ok", "configured"},
                    "requests": stats["requests"],
                    "successes": stats["successes"],
                    "failures": stats["failures"],
                    "rate_limits": stats["rate_limits"],
                    "last_status": stats["last_status"],
                    "last_error": stats["last_error"],
                }
            any_ready = any(p.is_configured for p in self._providers.values())
            mode = self._primary_provider
            return {
                "primary_provider": mode,
                "manual_mode": mode == "manual" or not any_ready,
                "total_requests": self._total_requests,
                "total_fallbacks": self._total_fallbacks,
                "providers": provider_states,
            }


@lru_cache(maxsize=1)
def get_gateway() -> AIGateway:
    settings = get_settings()
    providers: dict[str, BaseLLMProvider] = {
        "gemini": GeminiProvider(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        ),
        "groq": GroqProvider(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        ),
    }
    return AIGateway(providers=providers, primary_provider=settings.primary_provider)