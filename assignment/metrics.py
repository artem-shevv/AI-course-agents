"""Метрики считаются по всем попыткам; не выбираем лучший из трёх ответов."""

from collections import defaultdict
from math import sqrt
from statistics import mean


def wilson(successes: int, total: int) -> tuple[float, float]:
    if not 0 <= successes <= total or total <= 0:
        raise ValueError("Некорректное число наблюдений")
    z = 1.959963984540054
    p, z2 = successes / total, z * z
    center = (p + z2 / (2 * total)) / (1 + z2 / total)
    radius = z * sqrt(p * (1 - p) / total + z2 / (4 * total**2)) / (1 + z2 / total)
    return max(0., center - radius), min(1., center + radius)


def summarize(rows: list[dict], repeats: int) -> dict:
    groups = defaultdict(list)
    for row in rows:
        groups[row["task_id"]].append(row)
    if not rows or any(len(group) != repeats for group in groups.values()):
        raise ValueError("Для каждой задачи нужно ровно n попыток")
    correct = sum(row["tool_correct"] for row in rows)
    return {
        "attempts": len(rows), "tasks": len(groups), "repeats": repeats,
        "passed": sum(row["passed"] for row in rows),
        "pass_at_1": mean(row["passed"] for row in rows),
        "pass_pow_3": mean(all(row["passed"] for row in group) for group in groups.values()),
        "tool_correct": correct, "tool_accuracy": correct / len(rows),
        "wilson_95": wilson(correct, len(rows)),
        "mean_input_tokens": mean(row["input_tokens"] for row in rows),
        "mean_output_tokens": mean(row["output_tokens"] for row in rows),
        "mean_total_tokens": mean(row["total_tokens"] for row in rows),
        "mean_steps": mean(row["model_steps"] for row in rows),
        "mean_cost_rub": mean(row["cost_rub"] for row in rows),
        "cost_rub": sum(row["cost_rub"] for row in rows),
    }
