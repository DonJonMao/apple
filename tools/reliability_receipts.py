"""Check generated kit receipts against the synthetic input ledger, without product imports."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_relay(root):
    files = sorted((root / "history/carry").glob("*/result.json"))
    assert len(files) == 5
    for file in files:
        item = read(file)
        prior = item["month_prior"]
        assert item["month_reopens"]
        if item["damage"] == "none":
            assert item["load_report"] == item["audit_bundle"] == "ok"
            assert [a["before"] for a in prior if a["prior_focus"]] == [
                "psa.ex.barbell_bench_press #2 2026-11-24"
            ]
            assert {a["old_id"] for a in prior} == {item["id"]}
        else:
            assert item["load_report"] != "ok" and item["audit_bundle"] != "ok"
            assert not prior and "未通过核验" in item["month_brief"]["safety"]
    return len(files)


def check_movements(root):
    for variant in ("first", "second", "both", "none", "gap", "abort"):
        output = read(root / f"lift/{variant}.json")
        rows = {r["set_uuid"]: r for r in output["inputs"]}
        pairs = [
            (rows[p["previous_set_id"]]["reps"], rows[p["current_set_id"]]["reps"])
            for p in output["seq_pairs"]
        ]
        assert pairs == [(12, 13), (8, 9)]
        support = " ".join(output["W8"]["support"])
        assert "12 → 9" not in support and "8 → 13" not in support
        if variant not in ("gap", "abort"):
            assert "12 → 13" in support and "8 → 9" in support
    for case, safety in (
        ("abort_lighter", True),
        ("abort_protocol", True),
        ("abort_bar", False),
        ("abort_bar_changed", True),
    ):
        result = read(root / f"lift/stop_{case}.json")
        assert any(c["kind"] == "safety" for c in result["checks"]) == safety
    checks = read(root / "lift/checks.json")
    assert len(checks) == 4 and all(row["pass"] for row in checks)
    return dict(sequence_cases=6, attempt_checks=len(checks))


def check_body(root):
    pairs = read(root / "body/first/walk.json")
    sleep = [case for case in pairs if case["expected"]]
    assert len(sleep) == 8 and sum(len(case["expected"]) for case in sleep) == 24
    for case in sleep:
        assert [x["ids"] for x in case["actual"]] == case["expected"][::-1], case["scenario"]
    mixed = next(c for c in pairs if not c["expected"])
    assert [a["dates"] for a in mixed["actual"]] == mixed["all_pair_dates"][:4]
    pulse = {item["scenario"]: item for item in read(root / "body/heartrates/walk.json")}
    assert len(pulse) == 13
    for case in pulse.values():
        assert [a["dates"] for a in case["actual"]] == case["all_pair_dates"]
        assert all(len(set(a["ids"])) == 2 for a in case["actual"])
    for key, rate in (("disjoint", "63→61"), ("disjoint_up", "63→69")):
        text = pulse[key]["text"]
        assert "450→415" in text and rate in text and "无法判断是否共同变化" in text
        assert "线索不一致" not in text
    assert (
        "共同对照 1 对" in pulse["same_first_up"]["text"]
        and "62→68" in pulse["same_first_up"]["text"]
    )
    assert (
        "共同对照 1 对" in pulse["first_only"]["text"]
        and "线索不一致" in pulse["first_only"]["text"]
    )
    for key, known, review in (
        ("none", 420, 420),
        ("early", 450, 450),
        ("after", 420, 450),
        ("cutoff", 420, 420),
    ):
        data = read(root / f"body/nap/{key}/audit.json")
        assert data["metric"]["sleep_minutes"] == 420
        assert data["detail"] and all(
            f"练前已知 {known} 分钟" in line and f"截止回看 {review} 分钟" in line
            for line in data["detail"]
        )
        assert ("事后补入 30 分钟" in data["detail"][0]) == (review != known)
    return dict(sleep_pairs=24, pulse_scenarios=len(pulse), nap_scenarios=4)


def _actions(case):
    body = (case / "body.json").is_file()
    db = case / ("records.db" if body else ".local/healthzip.sqlite3")
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        rows = {
            uid: list(fields)
            for uid, *fields in conn.execute(
                "SELECT set_uuid,exercise_id,set_number,ended_at,revision,reps,load_value,load_unit,"
                "rest_recorded_s,rest_recorded_method,rir,pain_flag,quality_status FROM strength_set"
            )
        }
        raw, body_text = conn.execute(
            "SELECT r.payload_json,r.markdown FROM joint_period_report r"
        ).fetchone()
        assert body_text.encode() == (case / "month.md").read_bytes()
        (reading,) = conn.execute(
            "SELECT payload_json FROM report_content_object WHERE object_id=?",
            (json.loads(raw)["reading_ref"],),
        ).fetchone()
    summary = json.loads(reading)["multi_period"]["observation_summary"]
    doc = summary["month_document"]
    for item in doc["layout"]["action"]:
        if not item["fact_id"]:
            continue
        fact = doc["facts"][item["fact_id"]]
        main = [rows[uid] for uid in fact["refs"]]
        background = [
            rows[uid]
            for t in fact["sources"]["tracks"]
            for uid in t.get("background", {}).get("refs", ())
        ]
        yield dict(kind=fact["sources"]["kind"], main=main, background=background)


def compare(before, after):
    ledger = {}
    for md in sorted(after.rglob("month.md")):
        case = md.parent.relative_to(after)
        old, new = list(_actions(before / case)), list(_actions(after / case))
        for a, b in zip(old, new, strict=True):
            assert a["kind"] == b["kind"] and not a["background"], case
            assert a["main"] == b["main"] + b["background"], case
            if b["background"]:
                assert b["kind"] == "safety" and len(b["main"]) == len(b["background"]) == 1
                event, normal = b["main"][0], b["background"][0]
                assert (
                    event[:2] == normal[:2]
                    and event[2] > normal[2]
                    and event[-2]
                    and not normal[-2]
                )
        ledger[str(case)] = new
    assert len(ledger) == 235
    entries = [item for actions in ledger.values() for item in actions]
    stats = dict(
        links=len(entries),
        main=sum(len(t["main"]) for t in entries),
        background=sum(len(t["background"]) for t in entries),
    )
    assert stats == dict(links=257, main=1483, background=3)
    return stats, ledger


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("probes", "baseline", "current", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run with assertions enabled")
    stats = dict(
        relays=check_relay(args.probes), **check_movements(args.probes), **check_body(args.probes)
    )
    stats["actions"], cases = compare(args.baseline, args.current)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(dict(stats=stats, cases=cases), stream, ensure_ascii=False, indent=2)
    print(stats)
