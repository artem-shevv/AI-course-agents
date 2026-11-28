"""Тексты заданий и исходный код преподавателя отделены от решений студента."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_instructor_sources_match_pinned_upstream():
    metadata = json.loads((ROOT / "course_materials/source.json").read_text(encoding="utf-8"))
    for name in ("week2/assignment.md", "week2/practice/sdk_tasks.py", "week2/practice/week02_agents.ipynb"):
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == metadata["sha256"][name]


def test_all_task_wording_and_instructor_checks_are_unchanged():
    original = json.loads((ROOT / "week2/practice/week02_agents.ipynb").read_text(encoding="utf-8"))
    solved = json.loads((ROOT / "week2/practice/week02_agents_verified.ipynb").read_text(encoding="utf-8"))
    lookup = {cell["id"]: cell for cell in solved["cells"]}
    for cell in original["cells"]:
        if cell["cell_type"] == "markdown" or "".join(cell["source"]).startswith("# ПРОВЕРКА"):
            assert lookup[cell["id"]]["source"] == cell["source"]
