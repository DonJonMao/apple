"""Check the actual browser receipts against the cases, independently of the app."""

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPECTED = {
    "V02": {"M06", "load", "same_day_reversal"},
    "V04": {
        "W06",
        "third_target_counterexample",
        "duplicate_compound",
        "pull_week",
        "pull_month",
        "squat",
    },
    "V07": {"W09", "body", "W08", "W10", "W02", "ordinary", "no_rir", "zero_rir", "zero_reps"},
}


def get(path):
    return json.loads(path.read_text())


def inspect(folder):
    name = folder.name
    receipt = get(folder / "receipt.json")
    summary = get(folder / "summary.json")
    page = (folder / "screen.txt").read_text()
    md = (folder / "report.md").read_text()
    raw = get(folder / "raw.json")
    originals = {r["set_uuid"]: r for r in raw}
    graph = summary.get("graph") or {}
    marks = graph.get("marks", {})
    scopes = graph.get("scopes", [])
    areas = receipt.get("areas", [])
    assert receipt["case"] == name and name in EXPECTED[receipt["title"][0]]
    assert receipt["status"] == "captured" and receipt["model_calls"] == 0 and not receipt["errors"]
    assert receipt["ledger_before"] == receipt["ledger_after"]
    assert (folder / "download.md").read_bytes() == md.encode()
    assert hashlib.sha256(md.encode()).hexdigest() == receipt["download"]["sha256"]
    assert len(scopes) == len(areas)
    panels = 0
    checks = 0
    for key, png in (
        ("390-100", "390"),
        ("1440-100", "1440"),
        ("320-100", "320"),
        ("320-150", "320-150"),
    ):
        measurement = receipt[key]
        assert measurement["overflow"] <= 1 and all(
            e["horizontal"] <= 1 for e in measurement["elements"]
        ), (name, key)
        assert (folder / (png + ".png")).stat().st_size > 0
    for scope, area in zip(scopes, areas, strict=True):
        assert area["target"] == scope["label"]
        assert area["heading"] in page and area["heading"] in md
        if scope.get("brief"):
            for part in ("action", "body", "update"):
                assert scope["brief"][part] in area[part]
        for item in area["opened"].values():
            if not isinstance(item, dict):
                continue
            assert item["focus_returned"] and (folder / item["screenshot"]).exists()
            panels += 1
            for row in item["rows"]:
                p = marks[row["ref"]]
                original = originals[row["ref"]]
                assert original["revision"] == row["revision"] == p["revision"]
                assert f"原组 {row['ref']} · 修订 {row['revision']}" in md
                assert original["session_exercise_id"] in row["detail"] and p["date"] in row["text"]
                assert p["value"] == original["reps"]
                checks += 1
    if name in ("W09", "W08", "body", "zero_reps"):
        assert not graph and summary["coverage"]["recorded_work_sets"] == 0
        assert "尚无工作组实绩" in page
    if name == "W09":
        assert not raw and "身体记录不足" in page and "实填 0 次" not in page
    if name == "body":
        assert not raw and "7.5 小时" in page and "同来源" in page
    if name == "W08":
        assert raw and "历史有" in page and "平板" in page and "无周内走势" not in page
    if name == "zero_reps":
        assert len(raw) == 1 and raw[0]["completion_state"] == "aborted" and raw[0]["reps"] == 0
        assert "实填 0 次后中止" in md and "实填 0 次后中止" in page
    if name == "W10":
        assert len(marks) == 1 and "缺少相邻可比记录" in page
        assert "暂无同期对照" in areas[0]["aligned"]
        assert scopes[0]["rows"][0]["last"]["delta"] is None
    if name == "W02":
        assert all(a["plan_status"] == "not_selected" for a in summary["actions"])
        assert "有安排" in page and len(graph["sleep"]) == 2
    if name in ("ordinary", "squat"):
        assert scopes[0]["label"] == "按动作看" and "按动作看" in page
        assert ("后蹲少 1 次" if name == "squat" else "平板卧推少 2 次") in page
    if name in ("no_rir", "zero_rir"):
        text = areas[0]["opened"]["row-0"]["rows"][-1]["text"]
        assert ("自报余力 未填" if name == "no_rir" else "自报余力 0 次") in text
        assert areas[0]["table"].endswith("未填" if name == "no_rir" else "0 次")
    if name == "W06":
        chest, back = areas
        assert chest["target"] == "胸大肌" and back["target"] == "背阔肌"
        assert "11-21" in chest["body"] and "11-25" in chest["body"] and "回升" in chest["update"]
        assert "看配对" in chest["body"] and "sleep" not in back["opened"]
        assert (
            "缺少可比" in back["body"] and "保持" in back["update"] and "高位下拉" in back["action"]
        )
        assert [t["text"][:10] for t in back["opened"]["row-0"]["rows"]] == [
            "2026-11-20",
            "2026-11-26",
        ]
        assert "高位下拉" not in chest["table"] and "卧推" not in back["table"]
    if name == "third_target_counterexample":
        assert len(areas) == 3 and summary["coverage"]["recorded_work_sets"] == 18
        for a in areas[:2]:
            assert "60→68→70 bpm" in a["body"] and "削弱单一心率解释" in a["update"]
            assert "回落" in a["heading"]
            assert [p["bar"] for p in a["sessions"]] == ["10", "11", "12", "12", "10", "8"]
        shoulder = areas[2]
        assert shoulder["target"] == "三角肌" and "提高" in shoulder["heading"]
        assert "心率升高" not in shoulder["body"] and "持续保持" in shoulder["update"]
        assert [p["bar"] for p in shoulder["sessions"]] == ["8", "9", "10", "10", "11", "12"]
    if name == "duplicate_compound":
        assert len(areas) == 2 and summary["coverage"]["recorded_work_sets"] == 6
        assert scopes[0]["rows"][0]["refs"] == scopes[1]["rows"][0]["refs"]
        assert "6 个已记录工作组" in page
    if name == "pull_week":
        directions = {(r["name"], r["position"]): r["last"]["delta"] for r in scopes[0]["rows"]}
        assert directions == {
            ("高位下拉", 1): 1,
            ("高位下拉", 2): -2,
            ("坐姿绳索划船", 1): 0,
            ("坐姿绳索划船", 2): 0,
        }
        assert "下拉第 2 组少 2 次" in page and "下拉第 1 组多 1 次" in page
    if name == "pull_month":
        expected = {
            ("高位下拉", 1): [9, 10, 11],
            ("高位下拉", 2): [11, 9, 7],
            ("坐姿绳索划船", 1): [10] * 3,
            ("坐姿绳索划船", 2): [8] * 3,
        }
        assert len(scopes[0]["rows"]) == 4 and "下拉第 2 组回落" in page
        for r in scopes[0]["rows"]:
            assert [marks[q]["value"] for q in r["refs"]] == expected[(r["name"], r["position"])]
        assert all("看当天 4 组" in areas[0]["opened"][k]["label"] for k in ("day-1", "day-2"))
    if name == "same_day_reversal":
        early, late = [areas[0]["opened"][k] for k in ("day-2", "day-3")]
        assert early["label"] == late["label"] == "看本场 1 组"
        assert "11/3 08:03" in page and "11/3 18:03" in page
        a, b = [marks[x["rows"][0]["ref"]] for x in (early, late)]
        assert a["session_id"] != b["session_id"] and [a["value"], b["value"]] == [10, 7]
    if name in ("M06", "load"):
        opened = areas[0]["opened"]
        changes = [v for k, v in opened.items() if k.startswith("change-")]
        assert len(changes) == 2 and sum(x["stops"] for x in areas[0]["sessions"]) == 2
        pairs = [(marks[a], marks[b]) for r in scopes[0]["rows"] for a, b in r["pairs"]]
        assert all(
            x["exercise_position"] == y["exercise_position"] and x["load"] == y["load"]
            for x, y in pairs
        )
        if name == "M06":
            assert "上斜哑铃卧推分段看" in page and "最近 9→8 次" in page and "原位置 12 次" in md
            assert all(
                "动作换序" in c["label"] and c["rows"][0]["text"].startswith("2026-11-21")
                for c in changes
            )
            assert all("上斜" not in r["text"] for r in opened["sleep-4"]["rows"])
            assert [
                marks[r["ref"]]["value"] for r in opened["sleep-5"]["rows"] if "上斜" in r["text"]
            ] == [9, 8]
        else:
            assert "平板卧推分段看" in page and all("换重" in c["label"] for c in changes)
            assert {c["rows"][0]["text"][:10] for c in changes} == {"2026-11-21", "2026-11-25"}
            assert not any(
                "平板" in r["text"] for k in ("sleep-4", "sleep-5") for r in opened[k]["rows"]
            )
            values = [
                p for p in marks.values() if p["date"] >= "2026-11-16" and "平板" in p["exercise"]
            ]
            assert [
                originals[ref]["load_value"]
                for ref in sorted(
                    [ref for ref, p in marks.items() if p in values],
                    key=lambda ref: marks[ref]["date"],
                )
            ] == ["60", "65", "60"]
    return dict(
        case=name,
        kind=receipt["title"][0],
        label=receipt["title"][1],
        dialogs=panels,
        records_with_repeated_checks=checks,
        open_s=round(receipt["reopen_s"], 3),
        widths=4,
        download=receipt["download"]["sha256"],
        model_calls=0,
    )


def review(root):
    rows = []
    for v, cases in EXPECTED.items():
        for name in sorted(cases):
            try:
                rows.append(inspect(root / name))
            except Exception:
                print(name, file=sys.stderr)
                raise
    return {
        "count": len(rows),
        "cases": rows,
        "dialogs": sum(x["dialogs"] for x in rows),
        "records_with_repeated_checks": sum(x["records_with_repeated_checks"] for x in rows),
        "viewports": sum(x["widths"] for x in rows),
    }


if __name__ == "__main__":
    print(
        json.dumps(
            review(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "screens"),
            ensure_ascii=False,
            indent=2,
        )
    )
