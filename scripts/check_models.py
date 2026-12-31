import sys

import httpx

from backend.app.core.config import get_settings

GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"


def check_gemini(api_key: str, timeout: float) -> int:
    if not api_key:
        print("GEMINI_API_KEY not set: skipped")
        return 0
    try:
        response = httpx.get(
            GEMINI_MODELS_URL,
            headers={"x-goog-api-key": api_key},
            timeout=timeout,
        )
        print(f"Gemini status: HTTP {response.status_code}")
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        print(f"Gemini check failed: {type(exc).__name__}")
        return 1
    models = payload.get("models", [])
    candidates = [
        item.get("name", "").removeprefix("models/")
        for item in models
        if "generateContent" in item.get("supportedGenerationMethods", [])
    ]
    filtered = [
        name
        for name in candidates
        if name and "embedding" not in name and "aqa" not in name
    ]
    print(f"Gemini generateContent models ({len(filtered)}):")
    for name in sorted(filtered):
        print(f"  - {name}")
    return 0


def check_groq(api_key: str, timeout: float) -> int:
    if not api_key:
        print("GROQ_API_KEY not set: skipped")
        return 0
    try:
        response = httpx.get(
            GROQ_MODELS_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
        print(f"Groq status: HTTP {response.status_code}")
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        print(f"Groq check failed: {type(exc).__name__}")
        return 1
    models = payload.get("data", [])
    active = sorted(
        item.get("id", "")
        for item in models
        if item.get("id") and item.get("active", True)
    )
    print(f"Groq active models ({len(active)}):")
    for name in active:
        print(f"  - {name}")
    return 0


def main() -> int:
    settings = get_settings()
    rc_gemini = check_gemini(settings.gemini_api_key, settings.llm_timeout_seconds)
    rc_groq = check_groq(settings.groq_api_key, settings.llm_timeout_seconds)
    return 1 if (rc_gemini != 0 or rc_groq != 0) else 0


if __name__ == "__main__":
    sys.exit(main())