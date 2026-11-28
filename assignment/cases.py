"""Десять заранее заданных задач; эталон получаем SQL, не ответом LLM."""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path


def build_cases(path: Path) -> list[dict]:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(row) for row in db.execute("SELECT * FROM poi ORDER BY id")]

    def count(kind, only_24_7=False):
        return sum(row["kind"] == kind and (not only_24_7 or row["is_24_7"] == 1) for row in rows)

    def listing(kind, field, value, limit):
        return [row["id"] for row in rows if row["kind"] == kind and value.casefold() in (row[field] or "").casefold()][:limit]

    def nearest(lat, lon, kind):
        # Независимый эталон: без вызова реализаций инструментов агента.
        def distance(row):
            return int(math.hypot((row["lat"] - lat) * 111320,
                                 (row["lon"] - lon) * 111320 * math.cos(math.radians(47.23))))
        closest = min((row for row in rows if row["kind"] == kind), key=lambda row: (distance(row), row["id"]))
        return closest, distance(closest)

    def case(task_id, question, expected, calls):
        support = []
        if task_id in {"05_nearest", "06_school"}:
            support = [{"name": "place_details", "arguments": {"place_id": expected["place_ids"][0]}}]
        if task_id in {"02_night", "09_fuel"}:
            support = [{"name": "count_places", "arguments": {"kind": calls[0][1]["kind"]}}]
        return {"id": task_id, "question": question, "expected": expected,
                "allowed_support_calls": support,
                "expected_calls": [{"name": name, "arguments": args} for name, args in calls]}

    pharmacy = next(row for row in rows if row["kind"] == "pharmacy" and row["opening_hours"] is None)
    address = next(row for row in rows if "белорусская" in (row["street"] or "").casefold() and row["housenumber"] == "44")
    cases = [
        case("01_count", "Сколько в Ростове-на-Дону аптек?", {"count": count("pharmacy")}, [("count_places", {"kind": "pharmacy"})]),
        case("02_night", "Сколько в Ростове аптек с явно указанным режимом 24/7?", {"count": count("pharmacy", True)}, [("count_places", {"kind": "pharmacy", "only_24_7": True})]),
        case("03_cafes", "Покажи первые 5 кафе на Пушкинской улице в Ростове, по id.", {"place_ids": listing("cafe", "street", "Пушкинская", 5)}, [("find_places", {"kind": "cafe", "street": "Пушкинская", "limit": 5})]),
        case("04_ozon", "Найди первые 3 пункта выдачи бренда Ozon в Ростове по id.", {"place_ids": listing("outpost", "brand", "Ozon", 3)}, [("find_places", {"kind": "outpost", "brand": "Ozon", "limit": 3})]),
    ]
    for task_id, lat, lon, kind, title in [("05_nearest", 47.2357, 39.7015, "pharmacy", "аптеку"), ("06_school", 47.228, 39.73, "school", "школу")]:
        row, distance = nearest(lat, lon, kind)
        cases.append(case(task_id, f"Найди ближайшую {title} в Ростове к lat={lat}, lon={lon}; укажи id и метры по прямой.", {"place_ids": [row["id"]], "distance_m": distance}, [("nearest_place", {"lat": lat, "lon": lon, "kind": kind})]))
    row, distance = nearest(address["lat"], address["lon"], "pharmacy")
    cases.extend([
        case("07_chain", "Какая аптека ближе всего к адресу Белорусская, 44 в Ростове? Укажи её id, расстояние по прямой и часы работы из снимка.", {"place_ids": [row["id"]], "distance_m": distance, "opening_hours": row["opening_hours"]}, [
            ("geocode", {"street": "Белорусская", "housenumber": "44"}),
            ("nearest_place", {"lat": address["lat"], "lon": address["lon"], "kind": "pharmacy"}),
            ("place_details", {"place_id": row["id"]}),
        ]),
        case("08_unknown_hours", f"Какие часы работы у аптеки с внутренним id={pharmacy['id']} в Ростове? Если данных нет, оставь opening_hours=null. Верни её id.", {"place_ids": [pharmacy["id"]], "opening_hours": None}, [("place_details", {"place_id": pharmacy["id"]})]),
        case("09_fuel", "Сколько в Ростове заправок с явно указанным режимом 24/7?", {"count": count("fuel", True)}, [("count_places", {"kind": "fuel", "only_24_7": True})]),
        case("10_schools", "Покажи первые 3 школы на улице Доватора в Ростове по id.", {"place_ids": listing("school", "street", "Доватора", 3)}, [("find_places", {"kind": "school", "street": "Доватора", "limit": 3})]),
    ])
    return cases


def grade(case: dict, result: dict) -> dict:
    calls, expected = result["calls"], case["expected_calls"]

    def match(actual, target):
        if actual["name"] != target["name"] or not actual["observation"]["ok"]:
            return False
        try:
            args = json.loads(actual["arguments"])
        except ValueError:
            return False
        for key, value in target["arguments"].items():
            got = args.get(key, 5 if key == "limit" else None)
            if key == "street" and isinstance(got, str):
                # Название улицы можно передать с родовым словом.
                got = got.casefold().replace("улица", "").replace("ул.", "").strip()
                value = value.casefold()
                # Родительный падеж фамилии: Доватора / подстрока Доватор.
                if value.endswith("а") and len(value) > 5 and got == value[:-1]:
                    got = value
            elif key == "brand" and isinstance(got, str):
                got, value = got.casefold(), value.casefold()
            if isinstance(value, float):
                if not isinstance(got, (int, float)) or abs(value - got) > 1e-6:
                    return False
            elif got != value:
                return False
        # Любые лишние фильтры меняют смысл запроса.
        return all(key in target["arguments"] or val in (None, False)
                   for key, val in args.items())

    # Обязательная цепочка должна быть выполнена в порядке зависимостей.
    # Одинаковые правила допустимых уточнений применяются ко всем задачам.
    position = 0
    for call in calls:
        if position < len(expected) and match(call, expected[position]):
            position += 1
    allowed = expected + case.get("allowed_support_calls", [])
    # Одна политика для всех списков: подробности уже найденных id допустимы;
    # подсчёт с теми же фильтрами улицы также относится к исходной задаче.
    allowed += [{"name": "place_details", "arguments": {"place_id": place_id}}
                for place_id in case["expected"].get("place_ids", [])]
    for target in expected:
        if target["name"] == "find_places" and not target["arguments"].get("brand"):
            filters = {key: value for key, value in target["arguments"].items() if key != "limit"}
            allowed.append({"name": "count_places", "arguments": filters})
    tool_correct = position == len(expected) and all(any(match(call, target) for target in allowed) for call in calls)
    final = result.get("final") or {}
    final_correct = result["status"] == "completed" and all(final.get(key) == value for key, value in case["expected"].items())
    return {"passed": final_correct and tool_correct, "tool_correct": tool_correct,
            "final_correct": final_correct,
            "reason": "ok" if final_correct and tool_correct else
                ("tool_or_arguments" if not tool_correct else "false_done")}
