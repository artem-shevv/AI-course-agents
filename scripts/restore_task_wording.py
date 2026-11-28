"""Возвращает исходный текст преподавателя, сохраняя решения и их выводы."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
original_path = ROOT / "course_materials/week02_agents.ipynb"
original = json.loads(original_path.read_text(encoding="utf-8"))
canonical = {cell["id"]: cell for cell in original["cells"]}
pristine_path = ROOT / "week2/practice/week02_agents.ipynb"
if not pristine_path.exists():
    pristine_path.write_bytes(original_path.read_bytes())

working_path = ROOT / "week2/practice/week02_agents_verified.ipynb"
working = json.loads(working_path.read_text(encoding="utf-8"))
before = [(cell["id"], cell["source"], cell.get("outputs"), cell.get("execution_count"))
          for cell in working["cells"] if cell["cell_type"] == "code"]
for cell in working["cells"]:
    if cell["cell_type"] == "markdown" and cell["id"] in canonical:
        cell["source"] = canonical[cell["id"]]["source"]
if not any(cell["id"] == "student_notes" for cell in working["cells"]):
    working["cells"].append({"cell_type": "markdown", "id": "student_notes", "metadata": {}, "source": [
        "## Примечания студента: локальная адаптация\n",
        "\n",
        "Формулировки выше восстановлены дословно из курса. Полный исходный ноутбук\n",
        "без решений и изменений кода — [week02_agents.ipynb](./week02_agents.ipynb).\n",
        "Эта копия содержит выполненные решения и ранее проверенную адаптацию\n",
        "под локальное окружение и единственный маршрут Polza; настройки описаны\n",
        "в [README проекта](../../README.md). Проверки преподавателя не изменены.\n",
        "\n",
        "- Задача 5: в решении последняя реплика уточняет область до всего города,\n",
        "  потому что исходная проверка считает 19 аптек по всему Ростову.\n",
        "- Задача 6: явный стресс-запрос обеспечивает достижение лимита шагов\n",
        "  у выбранной модели; стоимость вычисляется по usage и снимку тарифа.\n",
        "- Задача 10: сбор фактов и формирование строгого ответа разделены;\n",
        "  выбранная модель в обоих этапах одна и та же. Расстояния проверяются по БД.\n",
        "\n",
        "Обязательное задание assignment реализовано отдельно, без агентного SDK:\n",
        "[check.py](../../check.py), [отчёт](../../REPORT.md).\n",
    ]})
after = [(cell["id"], cell["source"], cell.get("outputs"), cell.get("execution_count"))
         for cell in working["cells"] if cell["cell_type"] == "code"]
assert before == after, "Код или результаты изменились"
working_path.write_text(json.dumps(working, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print("Task wording restored; code and all saved outputs are unchanged.")
