"""Generate the public, task-level Terminal-Bench results from the source run."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools import results

_, source = results.load(ROOT / "results/terminal-bench/2026-11-18__sol-terra-omr")
source = results.counted(source)
result = {
    "benchmark": "Terminal-Bench 2.0",
    "date": "2026-11-18",
    "task_count": len({row["task"] for row in source}),
    "arms": {},
}
for name, model in (("sol", "gpt-6.1-sol"), ("omr", "omr/economy")):
    arm = [row for row in source if row["arm"] == name and row["series"] == 1]
    result["arms"][name] = {
        "model": model,
        "solved": results.measure(arm, "solved"),
        "usd": round(results.measure(arm, "usd"), 6),
        "tasks": [
            {key: task[key] for key in ("task", "solved", "usd")}
            for task in arm
        ],
    }
(ROOT / "site/assets/savings/terminal-bench-2.0-2026-11-18.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2) + "\n"
)
