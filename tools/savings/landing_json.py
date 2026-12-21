"""Generate the public, task-level Terminal-Bench results from the source run."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
source = json.loads((ROOT / "tools/savings/tbench-results-20261118.json").read_text())
result = {
    "benchmark": "Terminal-Bench 2.0",
    "date": "2026-11-18",
    "task_count": len(source["tasks"]),
    "arms": {},
}
for name, model in (("sol", "gpt-6.1-sol"), ("omr", "omr/economy")):
    arm = source["arms"][name]
    result["arms"][name] = {
        "model": model,
        "solved": arm["solved"][0],
        "usd": arm["usd"][0],
        "tasks": [
            {key: task[key] for key in ("task", "solved", "usd")}
            for task in arm["series"][0]["tasks"]
        ],
    }
(ROOT / "site/assets/savings/terminal-bench-2.0-2026-11-18.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2) + "\n"
)
