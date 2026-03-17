'''
Description: 
Author: zyq
Date: 2026-02-09 17:49:15
LastEditors: zyq
LastEditTime: 2026-03-04 09:30:39
'''

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field


class ConfigValidationError(Exception):
    """Configuration validation error."""


PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ENV_LOADED = False
ENV_LOCAL_PATH = PROJECT_ROOT / ".env.local"
ENV_LEGACY_PATH = PROJECT_ROOT / ".env"


class AppConfig(BaseModel):
    """Application configuration."""

    log_level: str = Field("INFO", description="Log level")
    log_dir: str = Field("logs", description="Log directory")
    auth_enabled: bool = Field(False, description="Enable auth")
    auth_secret_key: str = Field("", description="Auth secret key")
    auth_token_expire_hours: int = Field(
        24, description="Auth token expire hours", ge=1, le=168
    )

    TICKET_WORKFLOW_MONGO_HOST: str = Field(
        "127.0.0.1", description="MongoDB host"
    )
    TICKET_WORKFLOW_MONGO_PORT: int = Field(
        27017, description="MongoDB port", ge=1, le=65535
    )
    TICKET_WORKFLOW_MONGO_DATABASE: str = Field(
        "ticket_workflow", description="MongoDB database"
    )

    redis_host: str = Field("127.0.0.1", description="Redis host")
    redis_port: int = Field(6379, description="Redis port", ge=1, le=65535)
    redis_db: int = Field(2, description="Redis database", ge=0, le=15)
    redis_password: str | None = Field(None, description="Redis password")
    redis_max_connections: int = Field(
        10, description="Redis max connections", ge=1, le=100
    )

    llm_base_url: str = Field("", description="LLM base URL")
    llm_api_key: str = Field("", description="LLM API key")
    llm_model: str = Field("qwen3-max", description="LLM model name")
    llm_temperature: float = Field(0.2, description="LLM temperature", ge=0.0, le=2.0)
    llm_max_tokens: int = Field(1024, description="LLM max tokens", ge=1, le=89200)
    llm_timeout: int = Field(60, description="LLM timeout seconds", ge=1, le=300)
    llm_output_retries: int = Field(
        1, description="LLM output validation retries", ge=0, le=20
    )

    server_host: str = Field("0.0.0.0", description="Server host")
    server_port: int = Field(19999, description="Server port", ge=1, le=65535)

    task_modules: list[str] = Field(
        default_factory=lambda: [
            "agents.travel.workflow.task_entry",
        ],
        description="Task registration modules",
    )


class WorkerConfig(BaseModel):
    """ARQ worker configuration."""

    queue_name: str = Field("arq:ticket-workflow-queue", description="Queue name")
    max_jobs: int = Field(10, description="Max jobs")
    job_timeout: int = Field(3600, description="Job timeout seconds")
    keep_result: int = Field(86400, description="Keep result seconds")
    health_check_interval: int = Field(
        3600, description="Health check interval seconds"
    )
    retry_jobs: bool = Field(True, description="Retry failed jobs")
    max_tries: int = Field(3, description="Max tries")


def _load_env() -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    if ENV_LOCAL_PATH.exists():
        load_dotenv(ENV_LOCAL_PATH, override=False)
    elif ENV_LEGACY_PATH.exists():
        load_dotenv(ENV_LEGACY_PATH, override=False)
    _ENV_LOADED = True


def _get_env_str(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value


def _get_env_int(name: str, default: int) -> int:
    value = _get_env_str(name)
    return int(value) if value is not None else default


def _get_env_float(name: str, default: float) -> float:
    value = _get_env_str(name)
    return float(value) if value is not None else default


def _get_env_bool(name: str, default: bool) -> bool:
    value = _get_env_str(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def _get_env_list(name: str, default: list[str]) -> list[str]:
    value = _get_env_str(name)
    if value is None:
        return default
    items = [item.strip() for item in value.split(",") if item.strip()]
    return items or default


@lru_cache(maxsize=1)
def load_app_config() -> AppConfig:
    _load_env()
    config_data: dict[str, Any] = {
        "log_level": _get_env_str("LOG_LEVEL", "INFO"),
        "log_dir": _get_env_str("LOG_DIR", "logs"),
        "auth_enabled": _get_env_bool("AUTH_ENABLED", False),
        "auth_secret_key": _get_env_str("AUTH_SECRET_KEY", ""),
        "auth_token_expire_hours": _get_env_int("AUTH_TOKEN_EXPIRE_HOURS", 24),
        "TICKET_WORKFLOW_MONGO_HOST": _get_env_str(
            "TICKET_WORKFLOW_MONGO_HOST", "127.0.0.1"
        ),
        "TICKET_WORKFLOW_MONGO_PORT": _get_env_int(
            "TICKET_WORKFLOW_MONGO_PORT", 27017
        ),
        "TICKET_WORKFLOW_MONGO_DATABASE": _get_env_str(
            "TICKET_WORKFLOW_MONGO_DATABASE", "ticket_workflow"
        ),
        "redis_host": _get_env_str("TICKET_WORKFLOW_REDIS_HOST", "127.0.0.1"),
        "redis_port": _get_env_int("TICKET_WORKFLOW_REDIS_PORT", 6379),
        "redis_db": _get_env_int("TICKET_WORKFLOW_REDIS_DB", 2),
        "redis_password": _get_env_str("TICKET_WORKFLOW_REDIS_PASSWORD", None),
        "redis_max_connections": _get_env_int(
            "TICKET_WORKFLOW_REDIS_MAX_CONNECTIONS", 10
        ),
        "llm_base_url": _get_env_str("LLM_BASE_URL", ""),
        "llm_api_key": _get_env_str("LLM_API_KEY", ""),
        "llm_model": _get_env_str("LLM_MODEL", "qwen3-max"),
        "llm_temperature": _get_env_float("LLM_TEMPERATURE", 0.2),
        "llm_max_tokens": _get_env_int("LLM_MAX_TOKENS", 1024),
        "llm_timeout": _get_env_int("LLM_TIMEOUT", 60),
        "llm_output_retries": _get_env_int("LLM_OUTPUT_RETRIES", 1),
        "server_host": _get_env_str("SVR_HOST", "0.0.0.0"),
        "server_port": _get_env_int("SVR_PORT", 19999),
        "task_modules": _get_env_list(
            "TASK_MODULES",
            [
                "agents.travel.workflow.task_entry",
            ],
        ),
    }
    return AppConfig(**config_data)


@lru_cache(maxsize=1)
def load_worker_config() -> WorkerConfig:
    _load_env()
    config_data: dict[str, Any] = {
        "queue_name": _get_env_str("ARQ_QUEUE_NAME", "arq:ticket-workflow-queue"),
        "max_jobs": _get_env_int("ARQ_MAX_JOBS", 10),
        "job_timeout": _get_env_int("ARQ_JOB_TIMEOUT", 3600),
        "keep_result": _get_env_int("ARQ_KEEP_RESULT", 86400),
        "health_check_interval": _get_env_int("ARQ_HEALTH_CHECK_INTERVAL", 3600),
        "retry_jobs": _get_env_bool("ARQ_RETRY_JOBS", True),
        "max_tries": _get_env_int("ARQ_MAX_TRIES", 3),
    }
    return WorkerConfig(**config_data)


def get_app_config() -> AppConfig:
    return load_app_config()


def get_worker_config() -> WorkerConfig:
    return load_worker_config()
