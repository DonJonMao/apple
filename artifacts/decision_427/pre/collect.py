"""Collect compact checks and browser excerpts after isolated replays. No DB is copied."""

import json
import shutil
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def gather(work):
    for side, run in (("before", "old"), ("after", "new")):
        data = read(work / f"{run}.json")["pre"]
        rows = {}
        for case, today in data.items():
            row = {
                k: today.get(k)
                for k in (
                    "version",
                    "headline",
                    "brief",
                    "action",
                    "current_plan",
                    "body",
                    "body_summary",
                    "followup",
                    "reason",
                    "reassess",
                    "state",
                    "plan_check",
                )
            }
            later = today["later_observation"]
            if later:
                row["later"] = {
                    k: later.get(k)
                    for k in (
                        "label",
                        "set_position",
                        "set_uuid",
                        "revision",
                        "relation",
                        "lower",
                        "upper",
                        "planned_rir",
                        "sequence",
                        "prompt",
                        "previous",
                    )
                }
                row["records"] = [
                    [p["date"], p["id"], p["revision"], p["value"]] for p in later["records"]
                ]
            rows[case] = row
        save(HOME / f"{side}-service.json", rows)
        for full in sorted((work / f"pre-final-{side}").glob("*/result.json")):
            d = full.parent
            out = HOME / side / d.name
            out.mkdir(exist_ok=True, parents=True)
            raw = read(full)
            for name in ("signed.txt", "first.png"):
                shutil.copyfile(d / name, out / name)
            for name, scenarios in {
                "land": ["baseline-390", "different-390", "different-320"],
                "review-later": ["baseline-390", "different-390", "eight-390"],
                "review-body": ["short-390"],
                "review-pair": ["baseline-390"],
            }.items():
                if d.name in scenarios:
                    shutil.copyfile(d / f"{name}.png", out / f"{name}.png")
            for key in ("checks", "later_observation"):
                if key == "checks":
                    items = raw["signed"][key]
                else:
                    item = raw["signed"][key]
                    items = [item] if item else []
                for check in items:
                    check["records"] = [
                        {
                            k: p.get(k)
                            for k in (
                                "id",
                                "revision",
                                "date",
                                "value",
                                "rir",
                                "rest_recorded_s",
                                "session_exercise_id",
                            )
                        }
                        for p in check["records"]
                    ]
            save(out / "result.json", raw)
    navigation = {}
    for receipt in sorted(work.glob("repeat-*/*/receipt.json")):
        raw = read(receipt)
        result = {k: raw.get(k) for k in ("case", "checks", "errors", "status", "review_id")}
        if "focus" in raw:
            result["focus"] = {
                k: raw["focus"].get(k)
                for k in ("set", "instance", "caption", "accessible_name", "unit", "focus")
            }
        navigation[raw["case"]] = result
    save(HOME / "navigation.json", navigation)
    legacy = {}
    for scenario in ("five", "eight", "early"):
        raw = read(work / "reopened" / scenario / "next.json")
        original = read(HOME / "before" / f"{scenario}-390" / "result.json")
        assert original["historical_digest"] == raw["old_digests"]
        legacy[scenario] = {
            "checked_before_and_after": raw["old_digests"],
            "current": {
                k: raw["today"].get(k)
                for k in ("version", "action", "current_plan", "followup", "reassess")
            },
        }
    save(HOME / "legacy.json", legacy)
    appearance = read(work / "flow422final" / "receipt.json")
    save(
        HOME / "appearance.json",
        {
            key: appearance[key]
            for key in (
                "checks",
                "errors",
                "console",
                "remote",
                "browser",
                "review",
                "dark",
                "solid",
                "motion",
                "forced",
                "contrast",
                "restored",
                "range",
                "previous_unchanged",
            )
        },
    )


if __name__ == "__main__":
    gather(Path(sys.argv[1]).resolve())
