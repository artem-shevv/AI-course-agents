"""Проверяем настоящий код ячеек, не имитируя ответы модели."""

import ast
import json
from pathlib import Path

import pytest
from pydantic import BaseModel, Field, ValidationError

from sdk_tasks import Kind, TRUE_REPORT, FAKE_REPORT
from run_lab import select_cells

NOTEBOOK = Path(__file__).resolve().parents[1] / "week2/practice/week02_agents_verified.ipynb"


def cells():
    return {cell["id"]: "".join(cell["source"]) for cell in json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"] if cell["cell_type"] == "code"}


def test_every_agent_explicitly_uses_the_locked_model_and_settings():
    agent_count = 0
    for source in cells().values():
        if not source.startswith("#"):
            continue
        assert "!pip install" not in source and "!git clone" not in source
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Agent":
                arguments = {keyword.arg: ast.unparse(keyword.value) for keyword in node.keywords}
                assert arguments["model"] == "CHAT_MODEL"
                assert arguments["model_settings"] == "MODEL_SETTINGS"
                agent_count += 1
    assert agent_count >= 10


def test_task_three_enum_and_limit_are_real_runtime_constraints():
    tree = ast.parse(cells()["a017"])
    query_class = next(node for node in tree.body if isinstance(node, ast.ClassDef))
    namespace = {"BaseModel": BaseModel, "Field": Field, "Kind": Kind}
    exec(compile(ast.Module(body=[query_class], type_ignores=[]), "task3", "exec"), namespace)
    query = namespace["PlaceQuery"]
    assert query(kind="pharmacy").only_24_7 is False
    with pytest.raises(ValidationError):
        query(kind="аптека")
    with pytest.raises(ValidationError):
        query(kind="pharmacy", limit=0)


def test_task_seven_accepts_valid_report_and_rejects_each_invalid_boundary():
    namespace = {}
    exec(cells()["a033"], namespace)
    report = namespace["Report"]
    assert report(**TRUE_REPORT).places[0].demand == 34
    for data in (FAKE_REPORT, {**TRUE_REPORT, "checked_cells": 0}):
        with pytest.raises(ValidationError):
            report(**data)
    for field, value in (("demand", 999), ("demand", -1), ("competitor_distance_m", 0)):
        bad = {**TRUE_REPORT, "places": [{**TRUE_REPORT["places"][0], field: value}]}
        with pytest.raises(ValidationError):
            report(**bad)


def test_resume_replays_setup_and_only_requested_tasks():
    data = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    selected = select_cells(data, 6, 10, False)
    code_ids = [cell["id"] for cell in selected if cell["cell_type"] == "code"]
    assert code_ids[:2] == ["a002", "a004"]
    assert code_ids[2:] == [f"a{task * 4 + offset:03}" for task in range(6, 11) for offset in (4, 5, 6)]


def test_russian_instructions_are_preserved_in_utf8():
    sources = cells()
    assert "стресс-тест" in sources["a028"]
    assert all("????" not in source and "\ufffd" not in source for source in sources.values())


def test_task_ten_requires_exactly_three_places():
    tree = ast.parse(cells()["a044"])
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    namespace = {"BaseModel": BaseModel, "Field": Field}
    exec(compile(ast.Module(body=classes, type_ignores=[]), "task10", "exec"), namespace)
    answer = namespace["Answer"]
    for places in ([], TRUE_REPORT["places"]):
        with pytest.raises(ValidationError):
            answer(places=places, checked_cells=3)
    places = [{"lat": 47.23 + index * 0.001, "lon": 39.7, "demand": 34,
               "competitor_distance_m": 100, "why": "Проверено по БД"} for index in range(3)]
    assert len(answer(places=places, checked_cells=3).places) == 3
