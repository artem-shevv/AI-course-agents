"""Локальные ошибки HTTP тестируются без вымышленных успешных ответов LLM."""

import asyncio
import json

import httpx2 as httpx

from assignment.cases import grade
from assignment.loop import Trace, run_agent
from assignment.tools import PlaceTools
from practice_config import POLZA_API_BASE_URL, REQUIRED_MODEL, ProviderSettings, create_client


def test_http_error_is_logged_safely_and_is_not_retried(tmp_path):
    calls = []
    def unavailable(request):
        calls.append(request)
        return httpx.Response(503, json={"error": {"message": "test transport unavailable"}})
    async def scenario():
        settings = ProviderSettings(POLZA_API_BASE_URL, REQUIRED_MODEL, "unit-secret-never-log")
        trace = Trace(tmp_path / "failure.jsonl", settings.api_key)
        async with create_client(settings, transport=httpx.MockTransport(unavailable), record_usage=False) as client:
            result = await run_agent(client, settings, PlaceTools(), "Сколько в Ростове аптек?", trace)
        assert result["status"] == "api_error" and result["model_steps"] == 1
    asyncio.run(scenario())
    assert len(calls) == 1
    text = (tmp_path / "failure.jsonl").read_text(encoding="utf-8")
    assert "unit-secret-never-log" not in text
    assert '"status_code": 503' in text


def test_out_of_scope_never_reaches_model(tmp_path):
    async def scenario():
        settings = ProviderSettings(POLZA_API_BASE_URL, REQUIRED_MODEL, "unit-secret")
        for i, query in enumerate(["сделай калькулятор на python", "найди кинотеатры", "найди кафе в Москве"]):
            result = await run_agent(None, settings, PlaceTools(), query, Trace(tmp_path / f"{i}.jsonl", settings.api_key))
            assert result["status"] == "out_of_scope" and result["model_steps"] == 0
    asyncio.run(scenario())


def test_grade_rejects_lucky_answers_and_wrong_extra_filter():
    case = {"expected": {"count": 330}, "expected_calls": [
        {"name": "count_places", "arguments": {"kind": "pharmacy"}}]}
    result = {"status": "completed", "final": {"count": 330}, "calls": []}
    assert not grade(case, result)["passed"]
    result["calls"] = [{"name": "count_places", "arguments": json.dumps({"kind": "pharmacy", "only_24_7": True}), "observation": {"ok": True}}]
    assert not grade(case, result)["tool_correct"]


def test_cli_imports_and_defines_ten_nonempty_cases():
    import check
    check.ensure_database()
    cases = check.build_cases(check.DB_PATH)
    assert len(cases) == 10 and len({case["id"] for case in cases}) == 10
    assert cases[0]["expected"]["count"] == 330
    assert cases[1]["expected"]["count"] == 19
    assert len(cases[6]["expected_calls"]) == 3
    assert cases[7]["expected"]["opening_hours"] is None


def test_valid_support_lookup_is_not_a_wrong_tool():
    case = {"expected": {"place_ids": [42], "distance_m": 5},
            "expected_calls": [{"name": "nearest_place", "arguments": {"kind": "pharmacy", "lat": 47.23, "lon": 39.7}}],
            "allowed_support_calls": [{"name": "place_details", "arguments": {"place_id": 42}}]}
    result = {"status": "completed", "final": case["expected"], "calls": [
        {"name": target["name"], "arguments": json.dumps(target["arguments"]), "observation": {"ok": True}}
        for target in case["expected_calls"] + case["allowed_support_calls"]]}
    assert grade(case, result)["passed"]


def test_list_details_and_same_street_count_are_valid_support():
    case = {"expected": {"place_ids": [42]}, "expected_calls": [
        {"name": "find_places", "arguments": {"kind": "school", "street": "Доватора", "limit": 3}}]}
    actual = [case["expected_calls"][0],
              {"name": "find_places", "arguments": {"kind": "school", "street": "Доватор", "limit": 3}},
              {"name": "place_details", "arguments": {"place_id": 42}},
              {"name": "count_places", "arguments": {"kind": "school", "street": "Доватора"}}]
    result = {"status": "completed", "final": case["expected"], "calls": [
        {"name": call["name"], "arguments": json.dumps(call["arguments"]), "observation": {"ok": True}} for call in actual]}
    assert grade(case, result)["passed"]
    result["calls"][-1]["arguments"] = '{"kind":"school"}'
    assert not grade(case, result)["passed"]
