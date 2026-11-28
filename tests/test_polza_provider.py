"""Контракт Polza и снимок данных. Платных запросов и имитации LLM здесь нет."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from openai import APIStatusError
from agents import Agent, ModelSettings, OpenAIChatCompletionsModel, RunConfig, Runner

from make_poi_dataset import rows_from
from practice_config import (
    POLZA_API_BASE_URL, REQUIRED_MODEL, REQUIRED_PROVIDER,
    create_client, load_provider_settings, validate_routing,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    for name in ("BASE_URL", "API_KEY", "OPENAI_BASE_URL", "OPENAI_API_KEY", "MODEL", "PROVIDER", "REASONING_EFFORT"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path / ".env"


def write_config(path, **overrides):
    values = {"BASE_URL": POLZA_API_BASE_URL, "API_KEY": "local-test-placeholder", "MODEL": REQUIRED_MODEL, "REASONING_EFFORT": "none"}
    values.update(overrides)
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")


def test_missing_key_stops_before_any_request(env_file):
    with pytest.raises(RuntimeError, match="API_KEY"):
        load_provider_settings(env_file)


def test_user_format_normalizes_dashboard_and_locks_route(env_file):
    write_config(env_file, BASE_URL="https://polza.ai/dashboard/models/deepseek/deepseek-v4-flash3")
    settings = load_provider_settings(env_file)
    assert settings.base_url == POLZA_API_BASE_URL
    assert settings.model == REQUIRED_MODEL
    assert settings.provider == REQUIRED_PROVIDER
    assert "local-test-placeholder" not in repr(settings)
    body = settings.chat_options["extra_body"]
    assert body["provider"] == {"only": [REQUIRED_PROVIDER], "order": [REQUIRED_PROVIDER], "allow_fallbacks": False}
    assert body["reasoning"] == {"effort": "none"}
    assert "reasoning_effort" not in settings.chat_options


@pytest.mark.parametrize("overrides", [
    {"MODEL": "deepseek/deepseek-v4-pro"},
    {"MODEL": REQUIRED_MODEL + "@provider=other"},
    {"PROVIDER": "baidu/fp8"},
    {"BASE_URL": "https://api.other.example/v1"},
    {"BASE_URL": "https://polza.ai.evil.example/api/v1"},
    {"BASE_URL": "http://polza.ai/api/v1"},
    {"BASE_URL": "https://key@polza.ai/api/v1"},
    {"REASONING_EFFORT": "low"},
])
def test_other_models_routes_and_unsupported_modes_are_rejected(env_file, overrides):
    write_config(env_file, **overrides)
    with pytest.raises(RuntimeError):
        load_provider_settings(env_file)


def test_empty_local_key_does_not_use_an_inherited_key(env_file, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "inherited-key-must-not-be-used")
    write_config(env_file, API_KEY="")
    with pytest.raises(RuntimeError, match="API_KEY"):
        load_provider_settings(env_file)


def test_original_names_are_supported_without_exposing_key(env_file):
    env_file.write_text(f"OPENAI_BASE_URL={POLZA_API_BASE_URL}\nOPENAI_API_KEY=local-test-placeholder\nMODEL={REQUIRED_MODEL}\n", encoding="utf-8")
    assert load_provider_settings(env_file).api_key == "local-test-placeholder"


def test_configuration_is_reread_and_new_body_cannot_mutate_the_route(env_file):
    write_config(env_file)
    settings = load_provider_settings(env_file)
    settings.chat_options["extra_body"]["provider"]["only"].append("other")
    assert settings.chat_options["extra_body"]["provider"]["only"] == [REQUIRED_PROVIDER]
    write_config(env_file, API_KEY="replacement-local-placeholder")
    assert load_provider_settings(env_file).api_key == "replacement-local-placeholder"


@pytest.mark.parametrize("body", [
    {"model": REQUIRED_MODEL},
    {"model": REQUIRED_MODEL, "provider": {"only": [REQUIRED_PROVIDER], "allow_fallbacks": True}},
    {"model": REQUIRED_MODEL, "provider": {"only": [REQUIRED_PROVIDER, "other"], "allow_fallbacks": False}},
    {"model": "other", "provider": {"only": [REQUIRED_PROVIDER], "allow_fallbacks": False}},
])
def test_final_request_guard_rejects_unlocked_payloads(body):
    with pytest.raises(RuntimeError):
        validate_routing(body)


def test_real_sdk_serializes_locked_provider_before_http(env_file):
    write_config(env_file)
    settings = load_provider_settings(env_file)
    captured = []

    def reject_request(request):
        captured.append(json.loads(request.content))
        return httpx2.Response(400, json={"error": {"message": "Transport contract test: no model called"}})

    async def check():
        async with create_client(settings, transport=httpx2.MockTransport(reject_request), record_usage=False) as client:
            with pytest.raises(RuntimeError):
                await client.chat.completions.create(model=REQUIRED_MODEL, messages=[])
            assert captured == []
            with pytest.raises(APIStatusError):
                await client.chat.completions.create(model=REQUIRED_MODEL, messages=[], **settings.chat_options)
    asyncio.run(check())
    assert len(captured) == 1
    validate_routing(captured[0])
    assert captured[0]["reasoning"] == {"effort": "none"}


def test_snapshot_matches_first_task_reference_numbers():
    raw = json.loads((ROOT / "week2/practice/data/rostov_poi.json").read_text(encoding="utf-8"))
    places = rows_from(raw)
    pharmacies = [row for row in places if row[3] == "pharmacy"]
    assert len(places) == 8860
    assert len(pharmacies) == 330
    assert sum(row[9] == 1 for row in pharmacies) == 19


def test_agents_sdk_preserves_the_lock_in_the_final_http_request(env_file):
    write_config(env_file)
    settings = load_provider_settings(env_file)
    captured = []

    def reject_request(request):
        captured.append(json.loads(request.content))
        return httpx2.Response(400, json={"error": {"message": "Transport contract only"}})

    async def check():
        async with create_client(settings, transport=httpx2.MockTransport(reject_request), record_usage=False) as client:
            model = OpenAIChatCompletionsModel(model=settings.model, openai_client=client)
            agent = Agent(name="Route contract", model=model,
                          model_settings=ModelSettings(extra_body=settings.extra_body))
            with pytest.raises(APIStatusError):
                await Runner.run(agent, "Transport contract only", max_turns=1,
                                 run_config=RunConfig(tracing_disabled=True))
    asyncio.run(check())
    assert len(captured) == 1
    validate_routing(captured[0])
    assert captured[0]["reasoning"] == {"effort": "none"}
    assert "reasoning_effort" not in captured[0]
