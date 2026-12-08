"""Application settings loaded from environment variables."""

from functools import lru_cache
from typing import List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Application
    environment: str = Field(default="development", alias="ENVIRONMENT")
    secret_key: str = Field(default="dev-secret-change-in-production", alias="SECRET_KEY")
    backend_url: str = Field(default="http://localhost:8000", alias="BACKEND_URL")
    frontend_url: str = Field(default="http://localhost:5175", alias="FRONTEND_URL")
    cors_origins: List[str] = Field(
        default=["http://localhost:5175", "http://localhost:5173", "http://localhost:3000", "http://localhost"],
        alias="CORS_ORIGINS",
    )
    access_token_minutes: int = Field(default=60 * 8, alias="ACCESS_TOKEN_MINUTES")
    api_base_url: str = Field(default="http://localhost:8000/api", alias="API_BASE_URL")
    ws_url: str = Field(default="ws://localhost:8000/ws", alias="WS_URL")

    # Database
    database_url: str = Field(
        default="sqlite:///./testpilot.db",
        alias="DATABASE_URL",
    )

    # Redis
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    # AI Provider
    ai_provider: str = Field(default="nvidia", alias="AI_PROVIDER")
    ai_model: str = Field(default="nvidia/nemotron-3.5-super-vl-120b-a12b", alias="AI_MODEL")
    ai_vision_model: str = Field(
        default="nvidia/nemotron-vision-7b", alias="AI_VISION_MODEL"
    )
    max_tokens_per_request: int = Field(default=4096, alias="MAX_TOKENS_PER_REQUEST")
    temperature: float = Field(default=0.2, alias="TEMPERATURE")
    request_timeout: int = Field(default=60, alias="REQUEST_TIMEOUT")
    max_retries: int = Field(default=3, alias="MAX_RETRIES")
    token_budget_daily: int = Field(default=100000, alias="TOKEN_BUDGET_DAILY")
    max_llm_steps_per_session: int = Field(default=50, alias="MAX_LLM_STEPS_PER_SESSION")

    # Provider API keys (optional, per-provider)
    openai_api_key: Optional[str] = Field(default=None, alias="OPENAI_API_KEY")
    nvidia_api_key: Optional[str] = Field(default=None, alias="NVIDIA_API_KEY")
    groq_api_key: Optional[str] = Field(default=None, alias="GROQ_API_KEY")
    gemini_api_key: Optional[str] = Field(default=None, alias="GEMINI_API_KEY")
    anthropic_api_key: Optional[str] = Field(default=None, alias="ANTHROPIC_API_KEY")
    openrouter_api_key: Optional[str] = Field(default=None, alias="OPENROUTER_API_KEY")
    ollama_base_url: str = Field(
        default="http://host.docker.internal:11434", alias="OLLAMA_BASE_URL"
    )

    # Provider base URLs
    nvidia_base_url: str = Field(
        default="https://integrate.api.nvidia.com/v1", alias="NVIDIA_BASE_URL"
    )
    groq_base_url: str = Field(
        default="https://api.groq.com/openai/v1", alias="GROQ_BASE_URL"
    )

    # Browser
    max_browser_sessions: int = Field(default=5, alias="MAX_BROWSER_SESSIONS")
    # Headed Chromium inside Xvfb is used in Docker (BROWSER_HEADLESS=false).
    browser_headless: bool = Field(default=True, alias="BROWSER_HEADLESS")
    # Local/private targets (e.g. the demo site on localhost). Disable in production.
    allow_private_targets: bool = Field(default=True, alias="ALLOW_PRIVATE_TARGETS")
    # Max actions the agent may run in one session (execution limit).
    max_actions_per_session: int = Field(default=500, alias="MAX_ACTIONS_PER_SESSION")
    # Wall-clock limit for one session run (seconds).
    session_timeout_seconds: int = Field(default=3600, alias="SESSION_TIMEOUT_SECONDS")
    # Module sweep ("check every module"): how many menu items to test, and how many
    # tabs/buttons to click inside each one.
    explore_max_modules: int = Field(default=80, alias="EXPLORE_MAX_MODULES")
    explore_max_clicks: int = Field(default=12, alias="EXPLORE_MAX_CLICKS")
    # Repeated-click counts above this need explicit approval.
    repeated_click_approval_threshold: int = Field(default=20, alias="REPEATED_CLICK_APPROVAL_THRESHOLD")
    # A live (interactive) browser closes after this many seconds without use.
    live_browser_idle_seconds: int = Field(default=1800, alias="LIVE_BROWSER_IDLE_SECONDS")
    browser_viewport_width: int = Field(default=1280, alias="BROWSER_VIEWPORT_WIDTH")
    browser_viewport_height: int = Field(default=720, alias="BROWSER_VIEWPORT_HEIGHT")
    browser_timeout: int = Field(default=30000, alias="BROWSER_TIMEOUT")
    # How long a click/fill waits for its element. Short, so a missing element fails fast.
    action_timeout: int = Field(default=6000, alias="ACTION_TIMEOUT")
    # Task monitor watchdog: a step that runs longer than this is stopped and marked
    # "could not be checked" (module visits get 3x, repeated clicks 4x).
    step_watchdog_seconds: int = Field(default=60, alias="STEP_WATCHDOG_SECONDS")
    browser_ws_url: str = Field(
        default="ws://localhost:8080", alias="BROWSER_WS_URL"
    )
    vnc_password: str = Field(default="testpilot", alias="VNC_PASSWORD")

    # Artifact storage
    artifact_storage_path: str = Field(default="./artifacts", alias="ARTIFACT_STORAGE_PATH")
    artifact_storage_backend: str = Field(default="local", alias="ARTIFACT_STORAGE_BACKEND")

    # Security
    encryption_key: str = Field(default="change-me-to-a-32-byte-base64-key", alias="ENCRYPTION_KEY")
    allowed_hosts: List[str] = Field(default=["localhost", "127.0.0.1"], alias="ALLOWED_HOSTS")
    allowed_target_domains: List[str] = Field(
        default=["localhost", "127.0.0.1"], alias="ALLOWED_TARGET_DOMAINS"
    )
    rate_limit_requests_per_minute: int = Field(default=60, alias="RATE_LIMIT_REQUESTS_PER_MINUTE")

    # Celery
    celery_broker_url: str = Field(default="redis://localhost:6379/0", alias="CELERY_BROKER_URL")
    celery_result_backend: str = Field(default="redis://localhost:6379/0", alias="CELERY_RESULT_BACKEND")

    # Feature flags
    enable_visual_testing: bool = Field(default=True, alias="ENABLE_VISUAL_TESTING")
    enable_accessibility_testing: bool = Field(default=True, alias="ENABLE_ACCESSIBILITY_TESTING")
    enable_network_monitoring: bool = Field(default=True, alias="ENABLE_NETWORK_MONITORING")
    enable_report_pdf: bool = Field(default=True, alias="ENABLE_REPORT_PDF")
    enable_report_excel: bool = Field(default=True, alias="ENABLE_REPORT_EXCEL")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False
        populate_by_name = True
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
