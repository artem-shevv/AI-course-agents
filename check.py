"""uv run python check.py --n 3: 10 задач × 3 повтора × 2 описания."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PRACTICE = ROOT / "week2/practice"
sys.path.insert(0, str(PRACTICE))

from practice_config import create_client, load_provider_settings
from assignment.cases import build_cases, grade
from assignment.loop import SYSTEM, Trace, run_agent
from assignment.metrics import summarize
from assignment.tools import DB_PATH, PlaceTools


def save_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_database():
    if not DB_PATH.exists():
        from make_poi_dataset import RAW, build, rows_from
        build(rows_from(json.loads(RAW.read_text(encoding="utf-8"))))


def manifest(cases, repeats, tools):
    paths = [Path(__file__), *sorted((ROOT / "assignment").glob("*.py")),
             PRACTICE / "practice_config.py", PRACTICE / "lab_support.py",
             PRACTICE / "make_poi_dataset.py", PRACTICE / "data/polza_streamlake.json"]
    digest = hashlib.sha256(b"".join(path.read_bytes() for path in paths)).hexdigest()
    return {"format_version": 1, "implementation_sha256": digest,
            "dataset_sha256": hashlib.sha256((PRACTICE / "data/rostov_poi.json").read_bytes()).hexdigest(),
            "model": "deepseek/deepseek-v4-flash", "provider": "streamlake/fp8",
            "allow_fallbacks": False, "temperature": .2, "max_tokens": 512,
            "max_steps": 6, "seed_for_order": 20261129, "repeats": repeats,
            "system": SYSTEM, "tools_short": tools.schemas("short"),
            "tools_full": tools.schemas("full"), "cases": cases,
            "baseline": "full; reused as B, not a third independent series"}


def read_results(output):
    rows = []
    for path in sorted(output.glob("*.jsonl")):
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        grades = [event["result"] for event in events if event["event"] == "grade"]
        if len(grades) != 1:
            raise RuntimeError(f"Незавершённая траектория {path.name}; она сохранена. Используйте новую папку для нового эксперимента.")
        rows.extend(grades)
    return rows


def write_summary(output, repeats):
    rows = read_results(output)
    frozen = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in frozen["cases"]}
    for row in rows:
        row["original_grade"] = {key: row[key] for key in ("passed", "tool_correct", "final_correct", "reason")}
        row.update(grade(cases[row["task_id"]], row))
    save_json(output / "scoring.json", {
        "version": 2,
        "sha256": hashlib.sha256((ROOT / "assignment/cases.py").read_bytes()).hexdigest(),
        "rule": "Required calls in dependency order; schema-valid task-related support lookups allowed for all cases. Wrong filters and failed tool calls remain errors.",
        "source": "Original JSONL observations and original grades are immutable; results.json is rescored offline.",
    })
    summary = {variant: summarize([row for row in rows if row["variant"] == variant], repeats)
               for variant in ("short", "full")}
    summary["method"] = {"pass_at_1": "successes / all attempts",
                         "pass_pow_3": "tasks with all n successes / tasks",
                         "wilson": "95% interval on tool+argument correctness, unit=attempt",
                         "note": "Repeated tasks are dependent; descriptive intervals, not proof of superiority."}
    save_json(output / "results.json", rows)
    save_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


async def evaluate(args):
    output = args.output
    if args.report_only:
        frozen = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        write_summary(output, frozen["repeats"])
        return
    ensure_database()
    cases, tools = build_cases(DB_PATH), PlaceTools()
    frozen = manifest(cases, args.n, tools)
    settings = load_provider_settings()
    frozen["reasoning_effort"] = settings.reasoning_effort
    if output.exists() and any(output.iterdir()):
        if not args.resume:
            raise RuntimeError("Папка результатов уже существует: выберите --output или явно --resume.")
        if json.loads((output / "manifest.json").read_text(encoding="utf-8")) != frozen:
            raise RuntimeError("Код, данные или параметры изменились; возобновлять старый эксперимент нельзя.")
    else:
        output.mkdir(parents=True, exist_ok=True)
        save_json(output / "manifest.json", frozen)
    existing = {row["trial_id"] for row in read_results(output)}
    jobs = [(variant, case, repeat) for repeat in range(1, args.n + 1)
            for case in cases for variant in ("short", "full")]
    random.Random(20261129).shuffle(jobs)
    if len(existing) == len(jobs):
        write_summary(output, args.n)
        return
    # Обязательный preflight — один настоящий запрос до собственно эксперимента.
    from check_provider import main as preflight
    await preflight()
    limit = asyncio.Semaphore(args.concurrency)
    completed = len(existing)
    async with create_client(settings, record_usage=False) as client:
        async def trial(variant, case, repeat):
            nonlocal completed
            trial_id = f"{variant}_{case['id']}_r{repeat}"
            if trial_id in existing:
                return
            async with limit:
                trace = Trace(output / f"{trial_id}.jsonl", settings.api_key)
                result = await run_agent(client, settings, tools, case["question"], trace,
                                         variant=variant)
                row = {"trial_id": trial_id, "task_id": case["id"], "repeat": repeat,
                       "variant": variant, **result, **grade(case, result)}
                trace.write("grade", result=row)
                completed += 1
                print(f"[{completed}/{len(jobs)}] {trial_id}: {row['status']} passed={row['passed']} tools={row['tool_correct']} tokens={row['total_tokens']} RUB={row['cost_rub']:.6f}", flush=True)
                if not result["usage_complete"]:
                    raise RuntimeError("API/usage недоступен: остановка эксперимента без замены провайдера.")
        # TaskGroup отменяет остальные ожидающие задачи при ошибке API.
        async with asyncio.TaskGroup() as group:
            for job in jobs:
                group.create_task(trial(*job))
    write_summary(output, args.n)
    print("Результаты:", output.relative_to(ROOT) if output.is_relative_to(ROOT) else output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=3)
    parser.add_argument("--output", type=Path, default=ROOT / "runs" / ("assignment_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    parser.add_argument("--concurrency", type=int, choices=(1, 2), default=2)
    parser.add_argument("--resume", action="store_true", help="пропустить уже оплаченные и завершённые попытки")
    parser.add_argument("--report-only", action="store_true", help="пересчитать сохранённые метрики без API")
    args = parser.parse_args()
    if not 1 <= args.n <= 10:
        parser.error("n должен быть от 1 до 10")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(evaluate(args))


if __name__ == "__main__":
    main()
