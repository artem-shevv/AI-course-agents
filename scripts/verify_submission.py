"""Проверяет именно staged-содержимое; возможные секреты никогда не печатает."""

import json
import re
import subprocess
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.run(["git", "-c", f"safe.directory={ROOT.as_posix()}", *args],
                          cwd=ROOT, check=True, capture_output=True).stdout


def main():
    files = git("ls-files", "-z").decode("utf-8").strip("\0").split("\0")
    secrets = []
    if (ROOT / ".env").exists():
        for key, value in dotenv_values(ROOT / ".env").items():
            if value and re.search(r"KEY|TOKEN|SECRET|PASSWORD", key, re.I):
                secrets.append(value.encode())
    patterns = [rb"\bsk-[A-Za-z0-9_-]{24,}\b", rb"\bgh[pousr]_[A-Za-z0-9]{24,}\b"]
    failures = []
    total = 0
    for name in files:
        path = Path(name)
        if ((path.name.startswith(".env") and path.name != ".env.example")
                or any(part in {".venv", "__pycache__", ".verification"} for part in path.parts)
                or path.suffix in {".sqlite", ".pyc"}):
            failures.append((name, "runtime/private file"))
        content = git("show", ":" + name)
        total += len(content)
        if any(secret in content for secret in secrets) or any(re.search(pattern, content) for pattern in patterns):
            failures.append((name, "possible secret; value omitted"))
    if failures:
        print(json.dumps({"failures": failures}, ensure_ascii=False))
        raise SystemExit(1)
    print(json.dumps({"staged_files": len(files), "bytes": total,
                      "local_secret_values_checked": len(secrets), "secret_scan": "passed",
                      "runtime_files": "excluded"}))


if __name__ == "__main__":
    main()
