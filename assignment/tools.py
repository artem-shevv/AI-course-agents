"""Пять read-only инструментов. База преподавателя и его код не изменяются."""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Kind = Literal["pharmacy", "cafe", "restaurant", "fast_food", "supermarket",
               "convenience", "outpost", "bank", "school", "kindergarten",
               "playground", "park", "fuel"]
DB_PATH = Path(__file__).resolve().parents[1] / "week2/practice/poi.sqlite"


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Count(Arguments):
    kind: Kind
    street: str | None = Field(default=None, min_length=1, max_length=100)
    only_24_7: bool = False


class Find(Arguments):
    kind: Kind
    street: str | None = Field(default=None, min_length=1, max_length=100)
    brand: str | None = Field(default=None, min_length=1, max_length=100)
    limit: int = Field(default=5, ge=1, le=20)


class Address(Arguments):
    street: str = Field(min_length=1, max_length=100)
    housenumber: str = Field(min_length=1, max_length=20)


class Nearest(Arguments):
    lat: float = Field(ge=47.15, le=47.35)
    lon: float = Field(ge=39.50, le=39.90)
    kind: Kind


class Details(Arguments):
    place_id: int = Field(gt=0)


SCHEMAS = {"count_places": Count, "find_places": Find, "geocode": Address,
           "nearest_place": Nearest, "place_details": Details}
SHORT = {
    "count_places": "Считает места выбранного вида.",
    "find_places": "Находит места выбранного вида.",
    "geocode": "Находит координаты адреса.",
    "nearest_place": "Находит ближайшее место.",
    "place_details": "Возвращает подробности места.",
}
FULL = {
    "count_places": "Считает ВСЕ места вида kind в снимке Ростова, с фильтром street (подстрока названия улицы) и only_24_7=true (только явно круглосуточные). Используй для 'сколько', не считай длину ограниченного find_places. Результат — целое число объектов; неизвестные часы не считаются 24/7. Пример: {\"kind\":\"pharmacy\",\"only_24_7\":true}.",
    "find_places": "Возвращает до limit мест Ростова по kind, street и brand (подстроки без учёта регистра), в порядке id. Используй для списка названий/id, НЕ для общего количества, расстояния или проверки 24/7. limit от 1 до 20, по умолчанию 5; координаты в градусах WGS84. Пример: {\"kind\":\"outpost\",\"brand\":\"Ozon\",\"limit\":3}.",
    "geocode": "Ищет до трёх адресных точек Ростова в локальном снимке по street (подстрока) и точному housenumber (строка, включая корпус). Используй ПЕРЕД nearest_place, когда дан адрес без координат. Не определяет ближайшую аптеку и не ищет по названию заведения. Результат lat/lon в градусах WGS84; [] означает отсутствие адреса в снимке, координаты придумывать нельзя. Пример: {\"street\":\"Белорусская\",\"housenumber\":\"44\"}.",
    "nearest_place": "Ищет одно ближайшее место вида kind от lat/lon в пределах Ростова. Координаты WGS84 в градусах: lat 47.15–47.35, lon 39.50–39.90. Результат: id и distance_m — целые метры ПО ПРЯМОЙ, не маршрут пешком. Если дан адрес, сначала geocode; часы работы получай через place_details. Не используй для подсчёта объектов. Пример: {\"lat\":47.2357,\"lon\":39.7015,\"kind\":\"pharmacy\"}.",
    "place_details": "Возвращает запись OSM по числовому place_id, полученному от find_places или nearest_place; id можно взять из запроса пользователя. Используй для opening_hours/адреса/бренда. Не ищет по названию и не вычисляет расстояние. opening_hours=null означает 'нет данных', не 'закрыто'. Координаты в градусах, часы — исходная строка OSM. Пример: {\"place_id\":123456}.",
}


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    """Учебное приближение преподавателя: метры по прямой, не маршрутизация."""
    return int(math.hypot((lat1 - lat2) * 111320,
                         (lon1 - lon2) * 111320 * math.cos(math.radians(47.23))))


def fold(text: str | None) -> str:
    return (text or "").casefold().replace("ё", "е")


class PlaceTools:
    def __init__(self, path: Path = DB_PATH):
        self.path = path

    def schemas(self, variant: str) -> list[dict]:
        descriptions = {"short": SHORT, "full": FULL}[variant]
        return [{"type": "function", "function": {
            "name": name, "description": descriptions[name],
            "parameters": schema.model_json_schema(),
        }} for name, schema in SCHEMAS.items()]

    def call(self, name: str, raw_arguments: str) -> dict:
        """Любая ожидаемая ошибка — observation, а не падение агентного цикла."""
        if name not in SCHEMAS:
            return {"ok": False, "error": "unknown_tool", "message": "Используй инструмент из списка."}
        try:
            args = SCHEMAS[name].model_validate_json(raw_arguments)
            # mode=ro предотвращает создание пустой БД при ошибке пути.
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                db.create_function("fold", 1, fold)
                db.create_function("distance_m", 4, distance_m)
                result = self._execute(db, name, args.model_dump())
            return {"ok": True, "result": result}
        except ValidationError as exc:
            return {"ok": False, "error": "invalid_arguments", "message": exc.errors(include_url=False, include_input=False)}
        except sqlite3.Error as exc:
            return {"ok": False, "error": "database_error", "message": str(exc)[:200]}

    @staticmethod
    def _execute(db: sqlite3.Connection, name: str, args: dict):
        if name in {"count_places", "find_places"}:
            where, params = ["kind = ?"], [args["kind"]]
            for key in ("street", "brand"):
                if args.get(key):
                    where.append(f"instr(fold({key}), ?) > 0")
                    params.append(fold(args[key]))
            if args.get("only_24_7"):
                where.append("is_24_7 = 1")
            clause = " AND ".join(where)
            if name == "count_places":
                return db.execute(f"SELECT COUNT(*) FROM poi WHERE {clause}", params).fetchone()[0]
            rows = db.execute(f"SELECT id,name,brand,street,housenumber,lat,lon FROM poi WHERE {clause} ORDER BY id LIMIT ?", params + [args["limit"]])
            return [dict(row) for row in rows]
        if name == "geocode":
            rows = db.execute("""SELECT street,housenumber,lat,lon FROM poi
                WHERE instr(fold(street), ?) > 0 AND fold(housenumber)=?
                ORDER BY id LIMIT 3""", (fold(args["street"]), fold(args["housenumber"])))
            return [dict(row) for row in rows]
        if name == "nearest_place":
            row = db.execute("""SELECT id,name,street,housenumber,
                distance_m(lat,lon,?,?) AS distance_m FROM poi WHERE kind=?
                ORDER BY distance_m,id LIMIT 1""", (args["lat"], args["lon"], args["kind"])).fetchone()
            return dict(row) if row else None
        row = db.execute("SELECT * FROM poi WHERE id=?", (args["place_id"],)).fetchone()
        return dict(row) if row else None
