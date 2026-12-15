"""Acceptance predicates on the real browser/SQLite receipts. Only old symptoms exit 1."""

import json
import sys
from pathlib import Path

out = Path(sys.argv[1])


def get(name):
    return json.loads((out / name).read_text())


def shown(label):
    path = out / "I" / (label + ".txt")
    return path.read_text() if path.exists() else ""


def contains(text, *words):
    return all(w in text for w in words)


for driver in ("C", "I", "controls", "replay", "custom", "dates", "resume"):
    if (out / (driver + ".exit")).read_text().strip() != "0":
        print("Driver did not complete:", driver)
        sys.exit(2)
c = get("Cdriver/C/receipt.json")
b = get("backend.json")
app = get("custom.json")
ui = get("browser.json")
i = get("I/steps.json")
steps = {s["label"]: s for s in i["steps"]}
assert "25-new" in steps and len(steps["25-new"]["reports"]) == 2
controls = get("controls/controls.json")
colors = {item["state"]: item for item in controls["log"] if "state" in item}
rows = [item for item in controls["log"] if "main" in item]
newest = "家用秤最近实测 82 kg · 12/13 20:00"
median = "12/13 日中位数 80 kg · 2 次"
active, ended = get("resume/resume.json")
checks = {
    "16 resume": active["sets"] == ended["sets"]
    and active["state"][0][0] == ended["state"][0][0]
    and active["state"][0][1] == "in_progress"
    and ended["state"][0][1] == "completed"
    and "继续本次训练" in active["visible"]
    and "开始训练" in ended["visible"],
    "12 weight UI": contains(
        ui["weight"]["text"],
        newest,
        median,
        "旅行秤最近实测 74 kg",
        "逐次实测首末 +1 kg",
        "按日中位数首末 -1 kg",
    ),
    "12 average control": "80.5 kg" in ui["overview"]["text"],
    "13 custom": contains(shown("06-custom-weight"), newest, median)
    and contains(shown("09-activity"), "腕表", "300 步", "1,100 步", "手机", "900 步")
    and "跑步 1 次" in shown("12-workout"),
    "13 sleep control": contains(shown("11-sleep"), "腕表", "手机", "7.5 小时", "6.0 小时"),
    "13 replay": "按当时已知资料回放" in shown("08-replay")
    and not any(t in shown("08-replay") for t in ("82 kg", "80 kg", "74 kg")),
    "13 monthly": all(
        contains(str(app[k][mode]), *tokens)
        for mode in ("custom", "month")
        for k, tokens in [
            ("weight", (newest, median)),
            ("activity", ("300 步", "1,100 步", "900 步")),
            ("sleep", ("7.5 小时", "6.0 小时")),
        ]
    ),
    "14 off on on off": [
        steps[label]["counts"]["cycle_event"]
        for label in ("02-import", "16-cycle", "17-cycle-again", "18-off")
    ]
    == [0, 1, 1, 1],
    "14 receipts": contains(shown("16-cycle"), "周期新增 1", "已存在 14")
    and "未重复写入" in shown("17-cycle-again"),
    "15 pending": contains(
        shown("20-options"), "2026-12-13", "82 kg", "80 kg", "体重待核对", "全部保留为独立测量"
    )
    and [r[3] for r in b["correction"]["weight_raw"]].count("pending_review") == 2,
    "15 revised": contains(shown("21-revised"), "最近实测 80 kg", "日中位数 79 kg")
    and "80.0 kg（来源：家用秤）" in (out / "I/25-new.md").read_text(),
    "15 signed original": (out / "I/15-old.md").read_bytes()
    == (out / "I/24-reopened.md").read_bytes()
    and steps["15-old"]["reports"][0] == steps["25-new"]["reports"][0],
    "16 overview": "当前没有进行中的训练" in steps["03-month"]["visible"]
    and "开始训练" in steps["03-month"]["visible"],
    "17 text": len(colors) >= 30 and all(v["ratio"] >= 4.5 for v in colors.values()),
    "17 control bounds": all(
        v["borderRatio"] >= 3 for k, v in colors.items() if k.endswith("-border")
    ),
    "17 font and page": all(
        r["main"][0] == r["main"][1]
        and r["main"][-1] == ("24px" if r["label"].endswith("150") else "16px")
        for r in rows
    ),
    "19 reexport": all(
        [b[k]["counts"][t] for t in ("workout", "workout_statistic", "workout_event")] == [1, 1, 1]
        for k in ("a", "a_cycle", "reexport", "correction")
    ),
    "19 new event": all(
        [steps[label]["counts"][t] for t in ("workout", "workout_statistic", "workout_event")]
        == [1, 1, 2]
        for label in ("22-added-event", "23-added-event-again")
    ),
    "C": c["passed"] and not c["errors"] and not c["blocked"],
    "I errors": not i["errors"] and not i["blocked"] and not controls["errors"],
}
if (out / "refresh.exit").exists():
    checks["13 desktop refresh"] = (out / "refresh.exit").read_text().strip() == "0"
for path in sorted(out.glob("*.exit")):
    if path.stem in (
        "ab",
        "ba",
        "a",
        "b",
        "mixed",
        "permutation",
        "regression-234",
        "reordered-234",
        "regression",
        "reordered",
        "migration",
        "apple-tests",
        "links",
        "W6-tests",
    ):
        checks[path.stem] = path.read_text().strip() == "0"
(out / "judge.json").write_text(json.dumps(checks, indent=2, ensure_ascii=False))
print(json.dumps(checks, indent=2, ensure_ascii=False))
sys.exit(0 if all(checks.values()) else 1)
