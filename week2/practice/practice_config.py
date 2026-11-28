"""Polza: только DeepSeek V4 Flash / streamlake/fp8, без запасных маршрутов."""

from __future__ import annotations

import json
import os
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from dotenv import dotenv_values
from openai import AsyncOpenAI, DefaultAsyncHttpxClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"
POLZA_API_BASE_URL = "https://polza.ai/api/v1"
REQUIRED_MODEL = "deepseek/deepseek-v4-flash"
REQUIRED_PROVIDER = "streamlake/fp8"
REQUEST_LOG = PROJECT_ROOT / "runs" / "week2_requests.jsonl"
TASK_LABEL: ContextVar[str] = ContextVar("lab_task", default="provider-check")


@dataclass(frozen=True)
class ProviderSettings:
    base_url: str
    model: str
    api_key: str = field(repr=False)
    provider: str = REQUIRED_PROVIDER
    reasoning_effort: str = "none"

    @property
    def extra_body(self) -> dict[str, Any]:
        return {
            "provider": {
                "only": [REQUIRED_PROVIDER],
                "order": [REQUIRED_PROVIDER],
                "allow_fallbacks": False,
            },
            "reasoning": {"effort": self.reasoning_effort},
        }

    @property
    def chat_options(self) -> dict[str, Any]:
        # Polza читает reasoning.effort, а не верхнеуровневый reasoning_effort.
        return {"extra_body": self.extra_body}


def load_provider_settings(env_path: Path = ENV_PATH) -> ProviderSettings:
    """Читает BASE_URL/API_KEY и прежние имена OPENAI_*. Секреты не печатает."""
    values = dotenv_values(env_path) if env_path.is_file() else {}

    def value(*names: str) -> str:
        # Явно пустое локальное поле блокирует унаследованный ключ процесса.
        for name in names:
            if name in values:
                return (values[name] or "").strip()
        for name in names:
            if name in os.environ:
                return os.environ[name].strip()
        return ""

    base_url = value("BASE_URL", "OPENAI_BASE_URL").rstrip("/") or POLZA_API_BASE_URL
    parsed = urlsplit(base_url)
    if (
        parsed.scheme != "https" or parsed.netloc != "polza.ai"
        or parsed.username is not None or parsed.password is not None
        or parsed.query or parsed.fragment
    ):
        raise RuntimeError("BASE_URL должен указывать на https://polza.ai/api/v1.")
    if base_url != POLZA_API_BASE_URL and not parsed.path.startswith("/dashboard/models/"):
        raise RuntimeError("Неподдерживаемый путь BASE_URL; используйте https://polza.ai/api/v1.")
    # Страница модели в кабинете не является API. MODEL из URL не извлекается.
    base_url = POLZA_API_BASE_URL
    model = value("MODEL") or REQUIRED_MODEL
    provider = value("PROVIDER") or REQUIRED_PROVIDER
    if model != REQUIRED_MODEL or provider != REQUIRED_PROVIDER:
        raise RuntimeError("В лабораторной разрешены только deepseek/deepseek-v4-flash и streamlake/fp8.")
    effort = value("REASONING_EFFORT") or "none"
    if effort not in {"none", "high", "xhigh"}:
        raise RuntimeError("Для выбранной модели допустимы REASONING_EFFORT=none, high, xhigh.")
    api_key = value("API_KEY", "OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Сохраните ключ Polza в поле API_KEY локального .env. В чат ключ не отправляйте.")
    return ProviderSettings(base_url, model, api_key, provider, effort)


def validate_routing(payload: dict[str, Any]) -> None:
    """Последняя проверка сериализованного запроса до отправки в сеть."""
    routing = payload.get("provider")
    if (
        payload.get("model") != REQUIRED_MODEL
        or not isinstance(routing, dict)
        or routing.get("only") != [REQUIRED_PROVIDER]
        or routing.get("allow_fallbacks") is not False
        or payload.get("models")
    ):
        raise RuntimeError("Запрос остановлен: модель/провайдер не закреплены или разрешён fallback.")


def create_client(settings: ProviderSettings, *, transport=None, record_usage: bool = True) -> AsyncOpenAI:
    """Один защищённый клиент для SDK и прямых запросов. HTTP-повторов нет."""
    if settings.base_url != POLZA_API_BASE_URL or settings.model != REQUIRED_MODEL or settings.provider != REQUIRED_PROVIDER:
        raise RuntimeError("Клиент разрешён только для выбранного маршрута Polza.")

    async def before_request(request):
        if str(request.url) != POLZA_API_BASE_URL + "/chat/completions":
            raise RuntimeError("Запрос за пределы разрешённого endpoint остановлен.")
        validate_routing(json.loads(request.content))
        request.extensions["lab_started"] = time.perf_counter()

    async def after_response(response):
        await response.aread()
        try:
            body = response.json()
        except ValueError:
            body = {}
        served_by = body.get("provider")
        if served_by is not None and served_by != REQUIRED_PROVIDER:
            raise RuntimeError("Ответ получен от неожиданного провайдера; выполнение остановлено.")
        if record_usage:
            record = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "task": TASK_LABEL.get(), "model": REQUIRED_MODEL,
                "requested_provider": REQUIRED_PROVIDER, "actual_provider": served_by,
                "allow_fallbacks": False, "response_id": body.get("id"),
                "status": response.status_code, "usage": body.get("usage"),
                "duration_s": round(time.perf_counter() - response.request.extensions["lab_started"], 3),
            }
            REQUEST_LOG.parent.mkdir(parents=True, exist_ok=True)
            with REQUEST_LOG.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    http_options: dict[str, Any] = {
        "event_hooks": {"request": [before_request], "response": [after_response]},
        "follow_redirects": False,
    }
    if transport is not None:
        http_options["transport"] = transport
    return AsyncOpenAI(
        api_key=settings.api_key, base_url=settings.base_url,
        timeout=45.0, max_retries=0,
        http_client=DefaultAsyncHttpxClient(**http_options),
    )
