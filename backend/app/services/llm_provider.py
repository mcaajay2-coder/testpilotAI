"""AI provider abstraction layer - multi-provider LLM integration."""

import json
import logging
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

import httpx
from openai import AsyncOpenAI

from app.core.config import settings

logger = logging.getLogger(__name__)


class LLMMessage:
    def __init__(self, role: str, content: str, image_url: Optional[str] = None):
        self.role = role
        self.content = content
        self.image_url = image_url

    def to_dict(self) -> Dict[str, Any]:
        d = {"role": self.role, "content": self.content}
        if self.image_url:
            d["content"] = [
                {"type": "text", "text": self.content},
                {"type": "image_url", "image_url": {"url": self.image_url}},
            ]
        return d


class LLMResponse:
    def __init__(
        self,
        content: str,
        provider: str,
        model: str,
        tokens_used: Optional[int] = None,
        latency_ms: Optional[int] = None,
        raw: Optional[Any] = None,
    ):
        self.content = content
        self.provider = provider
        self.model = model
        self.tokens_used = tokens_used
        self.latency_ms = latency_ms
        self.raw = raw


class BaseLLMProvider(ABC):
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.api_key = config.get("api_key", "")
        self.base_url = config.get("base_url", "")
        self.model = config.get("model", "")
        self.vision_model = config.get("vision_model", "")
        self.max_tokens = config.get("max_tokens", 4096)
        self.temperature = config.get("temperature", 0.2)
        self.timeout = config.get("timeout", 60)
        self.retry_limit = config.get("retry_limit", 3)

    @abstractmethod
    async def complete(
        self,
        messages: List[LLMMessage],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        structured: bool = False,
        **kwargs,
    ) -> LLMResponse:
        pass

    @abstractmethod
    async def get_available_models(self) -> List[str]:
        pass

    @abstractmethod
    async def test_connection(self) -> Dict[str, Any]:
        pass

    @property
    @abstractmethod
    def provider_name(self) -> str:
        pass

    @property
    def supports_vision(self) -> bool:
        return bool(self.vision_model)

    @property
    def supports_structured_output(self) -> bool:
        return False

    @property
    def supports_tool_calling(self) -> bool:
        return False


class OpenAICompatibleProvider(BaseLLMProvider):
    """Base class for OpenAI-compatible APIs (OpenAI, NVIDIA NIM, Groq, OpenRouter, Ollama)."""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout,
            max_retries=self.retry_limit,
        )

    async def complete(
        self,
        messages: List[LLMMessage],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        structured: bool = False,
        **kwargs,
    ) -> LLMResponse:
        start = time.time()
        model = kwargs.get("model", self.model)
        if structured:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            response = await self.client.chat.completions.create(
                model=model,
                messages=[m.to_dict() for m in messages],
                temperature=temperature if temperature is not None else self.temperature,
                max_tokens=max_tokens if max_tokens else self.max_tokens,
                **kwargs,
            )
            latency_ms = int((time.time() - start) * 1000)
            content = response.choices[0].message.content or ""
            tokens_used = (
                response.usage.total_tokens if response.usage else None
            )
            return LLMResponse(
                content=content,
                provider=self.provider_name,
                model=model,
                tokens_used=tokens_used,
                latency_ms=latency_ms,
                raw=response,
            )
        except Exception as e:
            logger.error(f"LLM completion error ({self.provider_name}): {e}")
            raise

    async def get_available_models(self) -> List[str]:
        try:
            models = await self.client.models.list()
            return [m.id for m in models.data]
        except Exception as e:
            logger.error(f"Failed to list models ({self.provider_name}): {e}")
            return []

    async def test_connection(self) -> Dict[str, Any]:
        # Call the models endpoint directly: get_available_models() swallows errors,
        # which would make a wrong key look like a successful connection.
        try:
            listing = await self.client.models.list()
            ids = [m.id for m in listing.data]
            return {
                "success": True,
                "provider": self.provider_name,
                "models_available": len(ids),
                "sample_models": ids[:5],
                "message": f"Connected; {len(ids)} model(s) available",
            }
        except Exception as e:
            return {"success": False, "provider": self.provider_name,
                    "error": f"{type(e).__name__}: {str(e)[:250]}"}

    @property
    def provider_name(self) -> str:
        return "openai-compatible"

    @property
    def supports_structured_output(self) -> bool:
        return True

    @property
    def supports_tool_calling(self) -> bool:
        return True


class NVIDIAProvider(OpenAICompatibleProvider):
    @property
    def provider_name(self) -> str:
        return "nvidia"


class GroqProvider(OpenAICompatibleProvider):
    @property
    def provider_name(self) -> str:
        return "groq"


class OpenRouterProvider(OpenAICompatibleProvider):
    @property
    def provider_name(self) -> str:
        return "openrouter"


class OllamaProvider(OpenAICompatibleProvider):
    @property
    def provider_name(self) -> str:
        return "ollama"


class GeminiProvider(BaseLLMProvider):
    """Google Gemini provider via OpenAI-compatible endpoint or native."""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.base_url = config.get("base_url", "https://generativelanguage.googleapis.com/v1beta")

    async def complete(
        self,
        messages: List[LLMMessage],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        structured: bool = False,
        **kwargs,
    ) -> LLMResponse:
        start = time.time()
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        model = kwargs.get("model", self.model or "gemini-1.5-pro")
        url = f"{self.base_url}/models/{model}:generateContent"
        # Convert messages to Gemini format
        contents = []
        for m in messages:
            role = "user" if m.role == "user" else "model"
            contents.append({"role": role, "parts": [{"text": m.content}]})
        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature if temperature is not None else self.temperature,
                "maxOutputTokens": max_tokens if max_tokens else self.max_tokens,
            },
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                latency_ms = int((time.time() - start) * 1000)
                content = ""
                if "candidates" in data and data["candidates"]:
                    parts = data["candidates"][0].get("content", {}).get("parts", [])
                    content = "".join(p.get("text", "") for p in parts)
                return LLMResponse(
                    content=content,
                    provider=self.provider_name,
                    model=model,
                    latency_ms=latency_ms,
                    raw=data,
                )
            except Exception as e:
                logger.error(f"Gemini completion error: {e}")
                raise

    async def get_available_models(self) -> List[str]:
        return ["gemini-1.5-pro", "gemini-1.5-flash"]

    async def test_connection(self) -> Dict[str, Any]:
        try:
            models = await self.get_available_models()
            return {"success": True, "provider": self.provider_name, "models": models}
        except Exception as e:
            return {"success": False, "provider": self.provider_name, "error": str(e)}

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def supports_structured_output(self) -> bool:
        return True


class AnthropicProvider(BaseLLMProvider):
    """Anthropic Claude provider."""

    async def complete(
        self,
        messages: List[LLMMessage],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        structured: bool = False,
        **kwargs,
    ) -> LLMResponse:
        start = time.time()
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        # Convert messages
        system = ""
        anthropic_messages = []
        for m in messages:
            if m.role == "system":
                system = m.content
            else:
                anthropic_messages.append({"role": m.role, "content": m.content})
        payload = {
            "model": kwargs.get("model", self.model or "claude-3-5-sonnet-20241022"),
            "max_tokens": max_tokens if max_tokens else self.max_tokens,
            "temperature": temperature if temperature is not None else self.temperature,
            "messages": anthropic_messages,
        }
        if system:
            payload["system"] = system
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                resp = await client.post(
                    "https://api.anthropic.com/v1/messages", headers=headers, json=payload
                )
                resp.raise_for_status()
                data = resp.json()
                latency_ms = int((time.time() - start) * 1000)
                content = ""
                for block in data.get("content", []):
                    if block.get("type") == "text":
                        content += block.get("text", "")
                return LLMResponse(
                    content=content,
                    provider=self.provider_name,
                    model=payload["model"],
                    latency_ms=latency_ms,
                    raw=data,
                )
            except Exception as e:
                logger.error(f"Anthropic completion error: {e}")
                raise

    async def get_available_models(self) -> List[str]:
        return ["claude-3-5-sonnet-20241022", "claude-3-haiku-20240307"]

    async def test_connection(self) -> Dict[str, Any]:
        try:
            models = await self.get_available_models()
            return {"success": True, "provider": self.provider_name, "models": models}
        except Exception as e:
            return {"success": False, "provider": self.provider_name, "error": str(e)}

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def supports_structured_output(self) -> bool:
        return True


PROVIDER_CLASSES = {
    "nvidia": NVIDIAProvider,
    "groq": GroqProvider,
    "openrouter": OpenRouterProvider,
    "ollama": OllamaProvider,
    "gemini": GeminiProvider,
    "anthropic": AnthropicProvider,
    "openai": OpenAICompatibleProvider,
}


def create_provider(config: Dict[str, Any]) -> BaseLLMProvider:
    provider_type = config.get("provider_type", "openai")
    cls = PROVIDER_CLASSES.get(provider_type, OpenAICompatibleProvider)
    return cls(config)


class LLMRouter:
    """Intelligent provider routing with fallback and rate-limit management."""

    def __init__(self, providers: Dict[str, BaseLLMProvider]):
        self.providers = providers
        self.primary = settings.ai_provider
        self.fallbacks: List[str] = []
        self.provider_health: Dict[str, bool] = {name: True for name in providers}

    def add_fallback(self, provider_name: str):
        if provider_name not in self.fallbacks:
            self.fallbacks.append(provider_name)

    async def complete_with_fallback(
        self,
        messages: List[LLMMessage],
        task_type: str = "general",
        structured: bool = False,
        **kwargs,
    ) -> LLMResponse:
        candidates = [self.primary] + self.fallbacks
        last_error = None
        for provider_name in candidates:
            provider = self.providers.get(provider_name)
            if not provider:
                continue
            if not self.provider_health.get(provider_name, True):
                continue
            try:
                response = await provider.complete(
                    messages,
                    structured=structured,
                    **kwargs,
                )
                return response
            except Exception as e:
                last_error = e
                self.provider_health[provider_name] = False
                logger.warning(
                    f"Provider {provider_name} failed for task {task_type}: {e}"
                )
                continue
        raise RuntimeError(f"All providers failed. Last error: {last_error}")

    async def test_all_providers(self) -> Dict[str, Any]:
        results = {}
        for name, provider in self.providers.items():
            results[name] = await provider.test_connection()
        return results

    def get_provider(self, name: str) -> Optional[BaseLLMProvider]:
        return self.providers.get(name)
