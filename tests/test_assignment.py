"""Проверяем контракт до обращения к платной модели; ответы LLM не подменяются."""

import json
import sqlite3

import pytest

from assignment.metrics import summarize, wilson
from assignment.tools import PlaceTools


@pytest.fixture
def places(tmp_path):
    path = tmp_path / "places.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE poi (id INTEGER, kind TEXT, name TEXT, brand TEXT,
          street TEXT, housenumber TEXT, is_24_7 INTEGER, opening_hours TEXT,
          lat REAL, lon REAL)""")
        db.executemany("INSERT INTO poi VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (1, "pharmacy", "Аптека", None, "Пушкинская улица", "10", 1, "24/7", 47.23, 39.7),
            (2, "pharmacy", "Другая", None, "Другая улица", "12", None, None, 47.24, 39.71),
            (3, "cafe", "Кафе", None, "Пушкинская улица", "10", 0, None, 47.23, 39.7),
        ])
    return PlaceTools(path)


def test_count_not_limited_by_search_and_unicode_filter(places):
    assert places.call("count_places", '{"kind":"pharmacy"}')["result"] == 2
    assert places.call("count_places", '{"kind":"pharmacy","street":"пушкинская","only_24_7":true}')["result"] == 1
    assert len(places.call("find_places", '{"kind":"pharmacy","limit":1}')["result"]) == 1


@pytest.mark.parametrize("name,args", [
    ("find_places", '{"kind":"cinema"}'),
    ("find_places", '{"kind":"pharmacy","limit":10000}'),
    ("nearest_place", '{"kind":"pharmacy","lat":0,"lon":0}'),
    ("count_places", '{"kind":"pharmacy","sql":"DROP TABLE poi"}'),
    ("place_details", '{"place_id":"not-a-number"}'),
    ("unknown", "{}"), ("count_places", "not json"),
])
def test_invalid_calls_become_observations(places, name, args):
    result = places.call(name, args)
    assert result["ok"] is False and result["error"]
    assert places.call("count_places", '{"kind":"pharmacy"}')["result"] == 2


def test_missing_database_is_an_observation_without_creating_file(tmp_path):
    path = tmp_path / "missing.sqlite"
    assert PlaceTools(path).call("count_places", '{"kind":"pharmacy"}')["ok"] is False
    assert not path.exists()


def test_distance_address_and_unknown_hours(places):
    assert places.call("geocode", '{"street":"Пушкинская","housenumber":"10"}')["result"][0]["lat"] == 47.23
    result = places.call("nearest_place", '{"kind":"pharmacy","lat":47.23,"lon":39.7}')["result"]
    assert result["id"] == 1 and result["distance_m"] == 0
    assert places.call("place_details", '{"place_id":2}')["result"]["opening_hours"] is None


def test_ab_changes_descriptions_only(places):
    short, full = places.schemas("short"), places.schemas("full")
    assert len(short) == len(full) == 5
    for a, b in zip(short, full):
        assert a["function"].pop("description") != b["function"].pop("description")
        assert a == b


def test_wilson_and_three_independent_successes():
    assert wilson(0, 30)[0] == pytest.approx(0, abs=1e-10)
    assert wilson(30, 30)[1] == pytest.approx(1)
    rows = [dict(task_id=task, passed=ok, tool_correct=ok, input_tokens=10,
                 output_tokens=2, total_tokens=12, cost_rub=0.01, model_steps=2)
            for task, ok in [("a", True), ("a", True), ("a", False),
                             ("b", True), ("b", True), ("b", True)]]
    result = summarize(rows, repeats=3)
    assert result["pass_at_1"] == pytest.approx(5 / 6)
    assert result["pass_pow_3"] == .5
    assert result["cost_rub"] == pytest.approx(.06)
    with pytest.raises(ValueError):
        summarize(rows[:-1], repeats=3)
