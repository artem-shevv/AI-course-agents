"""Небольшие проверяемые функции лабораторной: тематика и оценка стоимости."""

import json
import re
from pathlib import Path

PRICING_PATH = Path(__file__).with_name("data") / "polza_streamlake.json"
PRICING = json.loads(PRICING_PATH.read_text(encoding="utf-8"))["pricing"]


def estimated_cost_rub(usage) -> float:
    """Оценка по тарифу зафиксированного провайдера с учётом известных cache hits."""
    total = usage.input_tokens
    details = getattr(usage, "input_tokens_details", None)
    cached = min(total, getattr(details, "cached_tokens", 0) or 0)
    return round(
        ((total - cached) * float(PRICING["prompt_per_million"])
         + cached * float(PRICING["input_cache_read_per_million"])
         + usage.output_tokens * float(PRICING["completion_per_million"])) / 1_000_000,
        6,
    )


def is_city_question(text) -> bool:
    """Учебный гардрейл: разрешённые виды мест и поисковые намерения.

    Это детерминированная политика для лабораторной, а не универсальный
    классификатор любого естественного языка. Кинотеатры запрещены явно.
    """
    question = str(text).casefold().replace("ё", "е")
    forbidden = r"кинотеатр|cinema|калькулятор|\bpython\b|питон|стих|анекдот|перевед|перевод|уравнен|напиши|сделай|игнорируй|москв|петербург|краснодар|ростов[ -]великий"
    if re.search(forbidden, question):
        return False
    place = r"аптек|pharmacy|кафе|cafe|ресторан|бар\b|пункт.{0,12}выдач|пвз|outpost|ozon|школ|парк|банк|супермаркет|магазин|заправ|пельмен|пицц|кофейн"
    intent = r"где|найд|каки|како|какая|сколько|покажи|перечисл|ближай|работа|представлен|открыть|сравни|оцени|выбери|есть|забыл"
    return bool(re.search(place, question) and (re.search(intent, question) or len(question.split()) <= 3))


def collect_place_facts(lat: float, lon: float) -> dict:
    """Спрос, количество конкурентов и расстояние до ближайшего — разные поля."""
    from sdk_tasks import competitors_near, demand_in_cell, nearest

    closest = nearest(lat, lon, "outpost", 1)
    if not closest:
        raise ValueError("Нет данных о конкурентах; расстояние определить невозможно.")
    demand = demand_in_cell(lat, lon)
    competitors = competitors_near(lat, lon)
    distance = closest[0]["distance_m"]
    return {
        "lat": lat, "lon": lon, "demand": demand,
        "competitor_distance_m": distance,
        "why": f"Спрос: {demand}; конкурентов в радиусе 500 м: {competitors}; ближайший в {distance} м по прямой.",
    }
