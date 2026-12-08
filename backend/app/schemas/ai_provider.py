"""AI provider configuration schemas. API keys are write-only."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

PROVIDER_TYPES = "^(nvidia|groq|openai|gemini|anthropic|openrouter|ollama|custom)$"


class ProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    provider_type: str = Field(pattern=PROVIDER_TYPES)
    api_base_url: Optional[str] = Field(default=None, max_length=500)
    api_key: Optional[str] = Field(default=None, max_length=500)
    model_name: Optional[str] = Field(default=None, max_length=255)
    vision_model_name: Optional[str] = Field(default=None, max_length=255)
    max_tokens: int = Field(default=4096, ge=1, le=200000)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    request_timeout: int = Field(default=60, ge=5, le=600)
    retry_limit: int = Field(default=3, ge=0, le=10)
    token_budget: Optional[int] = Field(default=None, ge=0)
    rate_limit_rpm: Optional[int] = Field(default=None, ge=1)
    rate_limit_tpm: Optional[int] = Field(default=None, ge=1)
    is_enabled: bool = True
    is_fallback: bool = False
    priority: int = Field(default=0, ge=0, le=100)


class ProviderUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    api_base_url: Optional[str] = Field(default=None, max_length=500)
    api_key: Optional[str] = Field(default=None, max_length=500, description="Replaces the stored key")
    model_name: Optional[str] = Field(default=None, max_length=255)
    vision_model_name: Optional[str] = Field(default=None, max_length=255)
    max_tokens: Optional[int] = Field(default=None, ge=1, le=200000)
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    request_timeout: Optional[int] = Field(default=None, ge=5, le=600)
    retry_limit: Optional[int] = Field(default=None, ge=0, le=10)
    token_budget: Optional[int] = Field(default=None, ge=0)
    rate_limit_rpm: Optional[int] = Field(default=None, ge=1)
    rate_limit_tpm: Optional[int] = Field(default=None, ge=1)
    is_enabled: Optional[bool] = None
    is_fallback: Optional[bool] = None
    priority: Optional[int] = Field(default=None, ge=0, le=100)


class ProviderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    provider_type: str
    api_base_url: Optional[str] = None
    api_key_masked: Optional[str] = None
    has_api_key: bool
    model_name: Optional[str] = None
    vision_model_name: Optional[str] = None
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    request_timeout: Optional[int] = None
    retry_limit: Optional[int] = None
    token_budget: Optional[int] = None
    rate_limit_rpm: Optional[int] = None
    rate_limit_tpm: Optional[int] = None
    is_enabled: bool
    is_fallback: bool
    priority: int
    supports_structured_output: bool
    supports_tool_calling: bool
    supports_vision: bool
    created_at: datetime
    updated_at: datetime


class ProviderTestResponse(BaseModel):
    provider_id: int
    ok: bool
    latency_ms: Optional[int] = None
    detail: str
    models: list[str] = []
