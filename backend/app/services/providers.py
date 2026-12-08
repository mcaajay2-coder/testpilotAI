"""AI provider configuration: encrypted keys, masking, routing and connectivity tests.

API keys are encrypted at rest (Fernet, see core/security.py). They are never
returned by the API: responses only contain a masked suffix. Keys stored in the
database take priority; NVIDIA_API_KEY / GROQ_API_KEY environment variables act
as a fallback so a single key is enough to run the platform.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decrypt_value, encrypt_value
from app.models.config import AIProviderConfig
from app.security.url_policy import URLPolicyError, check_url
from app.services.llm_provider import LLMRouter, create_provider

# Public API base URLs for hosted providers. Custom endpoints must pass check_url().
DEFAULT_BASE_URLS = {
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "anthropic": "https://api.anthropic.com",
    "ollama": "http://localhost:11434",
}

# provider_type -> implementation class key in llm_provider.PROVIDER_CLASSES
IMPLEMENTATION = {
    "nvidia": "nvidia",
    "groq": "groq",
    "openai": "openai",
    "openrouter": "openrouter",
    "gemini": "gemini",
    "anthropic": "anthropic",
    "ollama": "ollama",
    "custom": "openai",  # any OpenAI-compatible endpoint
}

# Default models when none is configured (overridable per provider).
DEFAULT_MODELS = {
    # Checked against NVIDIA's catalogue (Dec 2026); Test in AI Settings lists what a key can use.
    "nvidia": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "groq": "llama-3.3-70b-versatile",
    "openai": "gpt-4o-mini",
    "openrouter": "meta-llama/llama-3.1-70b-instruct",
    "gemini": "gemini-1.5-flash",
    "anthropic": "claude-3-5-haiku-latest",
    "ollama": "llama3.1",
}


class ProviderConfigError(ValueError):
    pass


def mask_key(api_key: Optional[str]) -> Optional[str]:
    if not api_key:
        return None
    tail = api_key[-4:] if len(api_key) > 8 else ""
    return f"••••••••{tail}"


def normalise_base_url(provider_type: str, base_url: Optional[str]) -> str:
    url = (base_url or DEFAULT_BASE_URLS.get(provider_type) or "").strip().rstrip("/")
    if not url:
        raise ProviderConfigError("A base URL is required for custom providers")
    if provider_type != "ollama":
        try:
            check_url(url)
        except URLPolicyError as exc:
            raise ProviderConfigError(f"Invalid provider endpoint: {exc}") from exc
    return url


def encrypt_key(api_key: Optional[str]) -> Optional[str]:
    return encrypt_value(api_key) if api_key else None


def _config_dict(record: AIProviderConfig, api_key: str) -> Dict[str, Any]:
    return {
        "provider_type": IMPLEMENTATION.get(record.provider_type, "openai"),
        "name": record.name,
        "api_key": api_key,
        "base_url": normalise_base_url(record.provider_type, record.api_base_url),
        "model": record.model_name or DEFAULT_MODELS.get(record.provider_type, ""),
        "vision_model": record.vision_model_name or "",
        "max_tokens": record.max_tokens or settings.max_tokens_per_request,
        "temperature": record.temperature if record.temperature is not None else settings.temperature,
        "timeout": record.request_timeout or settings.request_timeout,
        "retry_limit": record.retry_limit if record.retry_limit is not None else settings.max_retries,
    }


def build_provider(record: AIProviderConfig):
    api_key = decrypt_value(record.api_key_encrypted) if record.api_key_encrypted else ""
    if record.provider_type != "ollama" and not api_key:
        raise ProviderConfigError(f"Provider '{record.name}' has no API key")
    return create_provider(_config_dict(record, api_key))


def _env_fallback_records() -> List[Dict[str, Any]]:
    """Providers configured only through environment variables."""
    out = []
    if settings.nvidia_api_key:
        out.append({"name": "NVIDIA NIM (env)", "provider_type": "nvidia", "key": settings.nvidia_api_key,
                    "model": settings.ai_model, "vision": settings.ai_vision_model, "priority": 10})
    if settings.groq_api_key:
        out.append({"name": "Groq (env)", "provider_type": "groq", "key": settings.groq_api_key,
                    "model": None, "vision": None, "priority": 20})
    return out


def build_router(db: Session, organization_id: int) -> LLMRouter:
    """Build a router from enabled provider configs, ordered by priority.

    Non-fallback providers are primaries; providers flagged is_fallback are only
    used after the primaries fail. Raises ProviderConfigError if nothing usable exists.
    """
    records = db.scalars(
        select(AIProviderConfig)
        .where(AIProviderConfig.is_enabled.is_(True))
        .where((AIProviderConfig.organization_id == organization_id) | (AIProviderConfig.organization_id.is_(None)))
        .order_by(AIProviderConfig.priority, AIProviderConfig.id)
    ).all()
    providers: Dict[str, Any] = {}
    primary: Optional[str] = None
    fallbacks: List[str] = []
    for record in records:
        try:
            impl = build_provider(record)
        except ProviderConfigError:
            continue
        name = f"cfg-{record.id}"
        providers[name] = impl
        if record.is_fallback:
            fallbacks.append(name)
        elif primary is None:
            primary = name
        else:
            fallbacks.append(name)
    if not providers:
        for env in _env_fallback_records():
            cfg = {
                "provider_type": IMPLEMENTATION[env["provider_type"]],
                "name": env["name"],
                "api_key": env["key"],
                "base_url": normalise_base_url(env["provider_type"], None),
                "model": env["model"] or DEFAULT_MODELS[env["provider_type"]],
                "vision_model": env["vision"] or "",
                "max_tokens": settings.max_tokens_per_request,
                "temperature": settings.temperature,
                "timeout": settings.request_timeout,
                "retry_limit": settings.max_retries,
            }
            name = f"env-{env['provider_type']}"
            providers[name] = create_provider(cfg)
            if primary is None:
                primary = name
            else:
                fallbacks.append(name)
    if not providers or primary is None:
        raise ProviderConfigError(
            "No AI provider is configured. Add an API key in AI Settings "
            "(NVIDIA NIM or Groq work with a single key)."
        )
    router = LLMRouter(providers)
    router.primary = primary
    for name in fallbacks:
        router.add_fallback(name)
    return router


def resolve_model_name(model: Optional[str], available: List[str]) -> Optional[str]:
    """Return the catalogue id for a model name typed without its namespace.

    NVIDIA ids look like "nvidia/nemotron-..."; users often paste only the part
    after the slash, which the API answers with 404. Only an unambiguous match
    is returned.
    """
    if not model or not available or model in available:
        return None
    short = model.split("/")[-1].lower()
    matches = [m for m in available if m.split("/")[-1].lower() == short]
    return matches[0] if len(matches) == 1 else None


async def test_record(record: AIProviderConfig, db: Optional[Session] = None) -> Dict[str, Any]:
    """Check connectivity, the model name, and a real chat completion for one stored provider.

    Listing models alone is not enough: a wrong model name still lists fine but
    fails every chat request with 404. If the model name is only missing its
    namespace prefix and the match is unambiguous, it is corrected (and saved when
    a db session is given).
    """
    from app.services.llm_provider import LLMMessage

    started = time.monotonic()
    try:
        impl = build_provider(record)
    except ProviderConfigError as exc:
        return {"ok": False, "latency_ms": None, "detail": str(exc), "models": []}
    try:
        result = await impl.test_connection()
    except Exception as exc:  # network and auth errors are reported, not raised
        return {"ok": False, "latency_ms": int((time.monotonic() - started) * 1000),
                "detail": f"{type(exc).__name__}: {str(exc)[:300]}", "models": []}
    ok = bool(result.get("success", result.get("ok", False)))
    models: List[str] = []
    try:
        models = (await impl.get_available_models())[:100]
    except Exception:
        models = []
    if not ok:
        detail = str(result.get("message") or result.get("error") or "Connection failed")
        return {"ok": False, "latency_ms": int((time.monotonic() - started) * 1000),
                "detail": detail[:300], "models": models}

    notes: List[str] = []
    corrected = resolve_model_name(impl.model, models)
    if corrected:
        notes.append(f"Model name corrected from '{impl.model}' to '{corrected}'.")
        impl.model = corrected
        if db is not None:
            record.model_name = corrected
            db.commit()
    try:
        await impl.complete([LLMMessage("user", "Reply with the word OK.")], max_tokens=32)
    except Exception as exc:
        hint = " Pick a model from the list below." if models else ""
        return {"ok": False, "latency_ms": int((time.monotonic() - started) * 1000),
                "detail": (f"Connected, but a chat request with model '{impl.model}' failed: "
                           f"{type(exc).__name__}: {str(exc)[:200]}.{hint}"),
                "models": models}
    latency = int((time.monotonic() - started) * 1000)
    notes.append(f"Chat with '{impl.model}' works.")
    return {"ok": True, "latency_ms": latency, "detail": " ".join(notes)[:300], "models": models}
