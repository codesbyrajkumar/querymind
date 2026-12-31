import time

import httpx

from backend.app.providers.base import (
    BaseLLMProvider,
    LLMResponse,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitError,
)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


class GroqProvider(BaseLLMProvider):
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float = 25.0,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            name="groq",
            api_key=api_key,
            model=model,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        self._transport = transport

    def _extract_text(self, payload: dict[str, object]) -> str:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderError("Groq returned no choices", provider=self.name)
        first = choices[0]
        if not isinstance(first, dict):
            raise ProviderError("Malformed Groq choice payload", provider=self.name)
        message = first.get("message")
        if not isinstance(message, dict):
            raise ProviderError("Groq choice missing message", provider=self.name)
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("Groq returned an empty response", provider=self.name)
        return content.strip()

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        if not self.api_key:
            raise ProviderConfigError("GROQ_API_KEY is not configured", provider=self.name)
        if not self.model:
            raise ProviderConfigError("GROQ_MODEL is not configured", provider=self.name)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            start = time.perf_counter()
            try:
                with httpx.Client(
                    timeout=self.timeout_seconds,
                    transport=self._transport,
                ) as client:
                    response = client.post(GROQ_CHAT_URL, headers=headers, json=body)
                latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            except httpx.TimeoutException as exc:
                last_exc = ProviderUnavailableError(
                    "Groq request timed out",
                    provider=self.name,
                )
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_exc from exc
            except httpx.TransportError as exc:
                last_exc = ProviderUnavailableError(
                    f"Groq transport error: {type(exc).__name__}",
                    provider=self.name,
                )
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_exc from exc

            if response.status_code == 429:
                last_exc = RateLimitError(
                    "Groq rate limit exceeded (HTTP 429)",
                    provider=self.name,
                    status_code=429,
                )
                if attempt < self.max_retries:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise last_exc

            if response.status_code in {500, 502, 503, 504}:
                last_exc = ProviderUnavailableError(
                    f"Groq temporarily unavailable (HTTP {response.status_code})",
                    provider=self.name,
                    status_code=response.status_code,
                )
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_exc

            if response.status_code >= 400:
                detail = self.sanitize_error(response.text)
                raise ProviderError(
                    f"Groq HTTP {response.status_code}: {detail}",
                    provider=self.name,
                    status_code=response.status_code,
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderError(
                    "Groq returned invalid JSON envelope",
                    provider=self.name,
                ) from exc

            raw_text = self._extract_text(payload)
            usage = payload.get("usage") if isinstance(payload, dict) else None
            prompt_tokens = (
                int(usage["prompt_tokens"])
                if isinstance(usage, dict) and isinstance(usage.get("prompt_tokens"), int)
                else None
            )
            completion_tokens = (
                int(usage["completion_tokens"])
                if isinstance(usage, dict) and isinstance(usage.get("completion_tokens"), int)
                else None
            )
            return LLMResponse(
                provider=self.name,
                model=self.model,
                raw_text=raw_text,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )

        if last_exc is not None:
            raise last_exc
        raise ProviderUnavailableError("Groq request failed", provider=self.name)