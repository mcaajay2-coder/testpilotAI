"""AI provider configuration routes. API keys are write-only and stored encrypted."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user, get_org_id
from app.models.config import AIProviderConfig
from app.models.user import User
from app.schemas.ai_provider import (
    ProviderCreate,
    ProviderResponse,
    ProviderTestResponse,
    ProviderUpdate,
)
from app.services import providers as provider_service
from app.services.providers import ProviderConfigError

router = APIRouter(prefix="/providers", tags=["ai providers"])

CAPABILITIES = {
    # Conservative defaults; a test-connection call refreshes the model list.
    "nvidia": {"structured": True, "tools": True, "vision": True},
    "groq": {"structured": True, "tools": True, "vision": False},
    "openai": {"structured": True, "tools": True, "vision": True},
    "openrouter": {"structured": True, "tools": True, "vision": True},
    "gemini": {"structured": True, "tools": True, "vision": True},
    "anthropic": {"structured": False, "tools": True, "vision": True},
    "ollama": {"structured": False, "tools": False, "vision": False},
    "custom": {"structured": False, "tools": False, "vision": False},
}


def _org_record(db: Session, user: User, provider_id: int) -> AIProviderConfig:
    record = db.get(AIProviderConfig, provider_id)
    if record is None or record.organization_id not in (user.organization_id, None):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Provider not found")
    if record.organization_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Built-in providers cannot be changed")
    return record


def to_response(record: AIProviderConfig) -> ProviderResponse:
    caps = CAPABILITIES.get(record.provider_type, {})
    has_key = bool(record.api_key_encrypted)
    key_plain = None
    if has_key:
        from app.core.security import decrypt_value

        key_plain = decrypt_value(record.api_key_encrypted)
    return ProviderResponse(
        id=record.id,
        name=record.name,
        provider_type=record.provider_type,
        api_base_url=record.api_base_url,
        api_key_masked=provider_service.mask_key(key_plain),
        has_api_key=has_key,
        model_name=record.model_name,
        vision_model_name=record.vision_model_name,
        max_tokens=record.max_tokens,
        temperature=record.temperature,
        request_timeout=record.request_timeout,
        retry_limit=record.retry_limit,
        token_budget=record.token_budget,
        rate_limit_rpm=record.rate_limit_rpm,
        rate_limit_tpm=record.rate_limit_tpm,
        is_enabled=record.is_enabled,
        is_fallback=record.is_fallback,
        priority=record.priority,
        supports_structured_output=record.supports_structured_output or caps.get("structured", False),
        supports_tool_calling=record.supports_tool_calling or caps.get("tools", False),
        supports_vision=bool(record.vision_model_name) and (record.supports_vision or caps.get("vision", False)),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.get("/types")
def provider_types(user: User = Depends(get_current_user)):
    """Provider types with default base URLs (no secrets)."""
    return [
        {"provider_type": t, "default_base_url": provider_service.DEFAULT_BASE_URLS.get(t),
         "default_model": provider_service.DEFAULT_MODELS.get(t)}
        for t in CAPABILITIES
    ]


@router.get("/status")
def provider_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Whether natural-language planning is available, and which providers would be used."""
    from app.services.providers import ProviderConfigError, build_router

    try:
        router = build_router(db, user.organization_id)
    except ProviderConfigError as exc:
        return {"configured": False, "message": str(exc), "providers": []}
    return {"configured": True, "message": "AI planner ready", "providers": list(router.providers.keys())}


@router.get("", response_model=List[ProviderResponse])
def list_providers(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(
        select(AIProviderConfig)
        .where(AIProviderConfig.organization_id == user.organization_id)
        .order_by(AIProviderConfig.priority, AIProviderConfig.id)
    ).all()
    return [to_response(r) for r in rows]


@router.post("", response_model=ProviderResponse, status_code=status.HTTP_201_CREATED)
def create_provider(payload: ProviderCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if payload.provider_type != "ollama" and not payload.api_key:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "An API key is required for this provider type")
    try:
        base = provider_service.normalise_base_url(payload.provider_type, payload.api_base_url)
    except ProviderConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    caps = CAPABILITIES.get(payload.provider_type, {})
    record = AIProviderConfig(
        name=payload.name,
        provider_type=payload.provider_type,
        api_base_url=base,
        api_key_encrypted=provider_service.encrypt_key(payload.api_key),
        model_name=payload.model_name or provider_service.DEFAULT_MODELS.get(payload.provider_type),
        vision_model_name=payload.vision_model_name,
        max_tokens=payload.max_tokens,
        temperature=payload.temperature,
        request_timeout=payload.request_timeout,
        retry_limit=payload.retry_limit,
        token_budget=payload.token_budget,
        rate_limit_rpm=payload.rate_limit_rpm,
        rate_limit_tpm=payload.rate_limit_tpm,
        is_enabled=payload.is_enabled,
        is_fallback=payload.is_fallback,
        priority=payload.priority,
        supports_structured_output=caps.get("structured", False),
        supports_tool_calling=caps.get("tools", False),
        supports_vision=caps.get("vision", False),
        organization_id=get_org_id(user),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return to_response(record)


@router.patch("/{provider_id}", response_model=ProviderResponse)
def update_provider(
    provider_id: int,
    payload: ProviderUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    record = _org_record(db, user, provider_id)
    data = payload.model_dump(exclude_unset=True)
    if "api_key" in data:
        new_key = data.pop("api_key")
        if new_key:
            record.api_key_encrypted = provider_service.encrypt_key(new_key)
    if "api_base_url" in data and data["api_base_url"]:
        try:
            data["api_base_url"] = provider_service.normalise_base_url(record.provider_type, data["api_base_url"])
        except ProviderConfigError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    for key, value in data.items():
        setattr(record, key, value)
    db.commit()
    db.refresh(record)
    return to_response(record)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(provider_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    record = _org_record(db, user, provider_id)
    db.delete(record)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{provider_id}/test", response_model=ProviderTestResponse)
async def test_provider(provider_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    record = _org_record(db, user, provider_id)
    result = await provider_service.test_record(record, db)
    return ProviderTestResponse(provider_id=record.id, **result)
