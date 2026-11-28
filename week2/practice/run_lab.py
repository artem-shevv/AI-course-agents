"""Воспроизводимый запуск ячеек .venv с сохранением настоящих результатов.

--offline проверяет синтаксис и исполняет только окружение и SQL-эталон.
Обычный запуск сначала проверяет Polza, затем выполняет ноутбук до --through.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import copy
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import nbformat
from nbclient import NotebookClient
from openai import APIConnectionError, APIStatusError

from practice_config import PROJECT_ROOT, REQUIRED_MODEL, REQUIRED_PROVIDER

NOTEBOOK = Path(__file__).with_name("week02_agents_verified.ipynb")
END_CELLS = {0: "a006", **{task: f"a{task * 4 + 6:03}" for task in range(1, 11)}}
CHECK_CELLS = {task: cell for task, cell in END_CELLS.items() if task}


def source_hash(notebook: dict) -> str:
    payload = [(cell["id"], "".join(cell["source"])) for cell in notebook["cells"]]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()


def redact(value, secret: str):
    if isinstance(value, str):
        return value.replace(secret, "[REDACTED]") if secret else value
    if isinstance(value, list):
        return [redact(item, secret) for item in value]
    if isinstance(value, dict):
        return {key: redact(item, secret) for key, item in value.items()}
    return value


def select_cells(data: dict, from_task: int, through: int, offline: bool) -> list:
    cells = data["cells"]
    if offline:
        return [copy.deepcopy(cell) for cell in cells if cell["id"] in {"a002", "a008"}]
    first = "a005" if from_task == 0 else f"a{from_task * 4 + 3:03}"
    start = next(index for index, cell in enumerate(cells) if cell["id"] == first)
    end = next(index for index, cell in enumerate(cells) if cell["id"] == END_CELLS[through])
    return copy.deepcopy(cells[:4] + cells[start:end + 1])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, choices=range(11), default=10)
    parser.add_argument("--from-task", type=int, choices=range(11), default=0)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.from_task > args.through:
        parser.error("--from-task не может быть больше --through")
    if Path(sys.prefix).resolve() != (PROJECT_ROOT / ".venv").resolve():
        raise RuntimeError("Запустите через uv run из окружения проекта.")

    data = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    initial_hash = source_hash(data)
    for cell in data["cells"]:
        if cell["cell_type"] == "code":
            source = "".join(cell["source"])
            if "????" in source or "\ufffd" in source:
                raise RuntimeError(f"Ячейка {cell['id']}: обнаружена потеря кодировки текста; запросы не отправляются.")
            compile(source, cell["id"], "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            if "!pip install" in source or "!git clone" in source:
                raise RuntimeError("Старая установочная ячейка: обновите ноутбук до локальной версии.")
    print("Синтаксис всех кодовых ячеек проверен.", flush=True)

    secret = ""
    if not args.offline:
        from practice_config import load_provider_settings
        from check_provider import main as check_provider
        settings = load_provider_settings()
        secret = settings.api_key
        try:
            asyncio.run(check_provider())  # одна настоящая проверка до любых заданий
        except APIStatusError as exc:
            raise RuntimeError(f"Polza вернула HTTP {exc.status_code}; другой маршрут не использовался.") from None
        except APIConnectionError:
            raise RuntimeError("Соединение с Polza не установлено; другой маршрут не использовался.") from None

    selected = select_cells(data, args.from_task, args.through, args.offline)
    job = nbformat.reads(json.dumps({
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": data["metadata"], "cells": selected,
    }), as_version=4)
    for cell in job.cells:
        if cell.cell_type == "code":
            cell.outputs, cell.execution_count = [], None

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    client = NotebookClient(job, timeout=240, kernel_name="rostov-agents-course")

    def on_cell_start(cell, cell_index):
        if cell.cell_type == "code":
            print(f"Выполняется {cell.id}: {cell.source.splitlines()[0]}", flush=True)
    client.on_cell_start = on_cell_start
    failed = None
    try:
        client.execute(cwd=str(PROJECT_ROOT))
    except Exception as exc:
        failed = redact(str(exc), secret)
    finally:
        updates = {cell.id: cell for cell in job.cells if cell.cell_type == "code"}
        for cell in data["cells"]:
            if cell["id"] in updates:
                executed = updates[cell["id"]]
                cell["outputs"] = redact(executed.outputs, secret)
                cell["execution_count"] = executed.execution_count
        if "language_info" in job.metadata:
            data["metadata"]["language_info"] = job.metadata.language_info
        current = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
        output_path = NOTEBOOK
        if source_hash(current) != initial_hash:
            # Сохраняем результаты отдельно, если студент редактировал код параллельно.
            output_path = PROJECT_ROOT / "runs" / "week02_agents.executed.ipynb"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    passed = []
    if not args.offline:
        for task, cell_id in CHECK_CELLS.items():
            cell = next(item for item in data["cells"] if item["id"] == cell_id)
            text = "".join(str(output.get("text", "")) for output in cell.get("outputs", []))
            if "ЗАДАЧА ЗАЧТЕНА" in text:
                passed.append(task)
    status = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": "offline" if args.offline else "live", "model": REQUIRED_MODEL,
        "provider": REQUIRED_PROVIDER, "allow_fallbacks": False,
        "from_task": args.from_task, "through": args.through, "passed_teacher_checks": passed,
        "error": failed, "notebook": str(output_path.relative_to(PROJECT_ROOT)),
    }
    status_path = PROJECT_ROOT / "runs" / ("week2_offline_status.json" if args.offline else "week2_live_status.json")
    status_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Результаты сохранены:", output_path, flush=True)
    print("Проверки преподавателя:", passed if not args.offline else "не запускались; запросов к модели не было")
    if failed:
        print(failed, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
