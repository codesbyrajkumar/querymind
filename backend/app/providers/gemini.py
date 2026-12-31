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

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiProvider(BaseLLMProvider):
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float = 25.0,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            name="gemini",
            api_key=api_key,
            model=model,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        self._transport = transport

    def _extract_text(self, payload: dict[str, object]) -> str:
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ProviderError("Gemini returned no candidates", provider=self.name)
        first = candidates[0]
        if not isinstance(first, dict):
            raise ProviderError("Malformed Gemini candidate payload", provider=self.name)
        content = first.get("content")
        if not isinstance(content, dict):
            raise ProviderError("Gemini candidate missing content", provider=self.name)
        parts = content.get("parts")
        if not isinstance(parts, list) or not parts:
            raise ProviderError("Gemini content missing parts", provider=self.name)
        texts: list[str] = []
        for part in parts:
            if isinstance(part, dict) and not part.get("thought", False):
                text = part.get("text")
                if isinstance(text, str):
                    texts.append(text)
        joined = "".join(texts).strip()
        if not joined:
            raise ProviderError("Gemini returned an empty response", provider=self.name)
        return joined

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> LLMResponse:
        if not self.api_key:
            raise ProviderConfigError("GEMINI_API_KEY is not configured", provider=self.name)
        if not self.model:
            raise ProviderConfigError("GEMINI_MODEL is not configured", provider=self.name)

        url = f"{GEMINI_API_BASE}/{self.model}:generateContent"
        headers = {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
        }
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json",
            },
        }

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            start = time.perf_counter()
            try:
                with httpx.Client(
                    timeout=self.timeout_seconds,
                    transport=self._transport,
                ) as client:
                    response = client.post(url, headers=headers, json=body)
                latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            except httpx.TimeoutException as exc:
                last_exc = ProviderUnavailableError(
                    "Gemini request timed out",
                    provider=self.name,
                )
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_exc from exc
            except httpx.TransportError as exc:
                last_exc = ProviderUnavailableError(
                    f"Gemini transport error: {type(exc).__name__}",
                    provider=self.name,
                )
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_exc from exc

            if response.status_code == 429:
                last_exc = RateLimitError(
                    "Gemini rate limit exceeded (HTTP 429)",
                    provider=self.name,
                    status_code=429,
                )
                if attempt < self.max_retries:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise last_exc

            if response.status_code in {500, 502, 503, 504}:
                last_exc = ProviderUnavailableError(
                    f"Gemini temporarily unavailable (HTTP {response.status_code})",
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
                    f"Gemini HTTP {response.status_code}: {detail}",
                    provider=self.name,
                    status_code=response.status_code,
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderError("Gemini returned invalid JSON envelope",
                                    provider=self.name,
                                    ) from exc

            raw_text = self._extract_text(payload)
            usage = payload.get("usageMetadata") if isinstance(payload, dict) else None
            prompt_tokens = (
                int(usage["promptTokenCount"])
                if isinstance(usage, dict) and isinstance(usage.get("promptTokenCount"), int)
                else None
            )
            completion_tokens = (
                int(usage["candidatesTokenCount"])
                if isinstance(usage, dict) and isinstance(usage.get("candidatesTokenCount"), int)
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
        raise ProviderUnavailableError("Gemini request failed", provider=self.name)