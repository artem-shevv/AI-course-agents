"""Фиксирует оригиналы преподавателя и сравнивает ячейки, не трогая код решений."""

import hashlib
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "828726f95ffc6433e046c975b4f45ab78c67e33b"
BASE = f"https://raw.githubusercontent.com/myurushkin/ai_course_mmcs/{COMMIT}/"


def main():
    output = ROOT / "course_materials"
    output.mkdir(exist_ok=True)
    hashes = {}
    for name in ("README.md", "readings.md", "week2/assignment.md", "week2/practice/week02_agents.ipynb", "week2/practice/sdk_tasks.py"):
        with urllib.request.urlopen(BASE + name, timeout=30) as response:
            content = response.read()
        hashes[name] = hashlib.sha256(content).hexdigest()
        if name.startswith("week2/") and not name.endswith("ipynb"):
            assert (ROOT / name).read_bytes() == content, f"Instructor file differs: {name}"
        else:
            target = output / Path(name).name
            target.write_bytes(content)
    (output / "source.json").write_text(json.dumps({"repository": "https://github.com/myurushkin/ai_course_mmcs", "commit": COMMIT, "sha256": hashes}, indent=2) + "\n", encoding="utf-8")
    original = json.loads((output / "week02_agents.ipynb").read_text(encoding="utf-8"))
    canonical = {cell["id"]: cell for cell in original["cells"]}
    for name in ("week02_agents.ipynb", "week02_agents_verified.ipynb"):
        path = ROOT / "week2/practice" / name
        if not path.exists():
            continue
        current = json.loads(path.read_text(encoding="utf-8"))
        differing = [(cell["id"], cell["cell_type"]) for cell in current["cells"]
                     if cell["id"] in canonical and cell["source"] != canonical[cell["id"]]["source"]]
        print(name, "changed original cells:", differing)
    print("Instructor assignment.md and sdk_tasks.py match upstream exactly.")


if __name__ == "__main__":
    main()
