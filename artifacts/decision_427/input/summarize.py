"""Print a compact, comparable selection of service readings. No product imports."""
import json
import sys
from pathlib import Path


def pre(row):
    keep = ("version", "headline", "action", "reassess", "body", "state", "plan_check")
    result = {field: row[field] for field in keep if isinstance(row.get(field), str)}
    observation = row.get("later_observation") or {}
    if isinstance(observation, dict):
        result["later"] = {k: observation.get(k) for k in (
            "set_position", "label", "sequence", "lower", "upper", "prompt"
        )}
    result["sleep_min"] = (row.get("sleep") or {}).get("value")
    return result


def summarize(data):
    results = {k: data[k] for k in ("week", "month", "follow")}
    results["pre"] = {k: pre(row) for k, row in data["pre"].items()}
    results["main"] = {
        k: dict(week=row["week"], month=row["month"], pre=pre(row["pre"]))
        for k, row in data["main"].items()
    }
    return results


if __name__ == "__main__":
    source = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(summarize(source), ensure_ascii=False, indent=2))
