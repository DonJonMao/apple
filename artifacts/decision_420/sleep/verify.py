"""Read the frozen local receipts and issued payloads. No product or network needed."""
import gzip
import json
import struct
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WHEN = "2026-12-05T17:10:00+08:00"
SCREENS = {"partial", "unknown", "protocol", "fatigue", "3-449", "3-225"}
TIMES = {449: "7 小时 29 分", 450: "7 小时 30 分", 225: "3 小时 45 分"}
UNAVAILABLE = {"clock", "missing", "unclassified", "late", "ambiguous"}


def get(path):
    return json.loads(path.read_text(encoding="utf-8"))


def issued(path, record):
    raw = json.loads(gzip.decompress(path.read_bytes()))
    assert raw["review_id"] == record.get("review_id", record.get("id"))
    assert raw["timezone"] == "Asia/Shanghai" and raw["cutoff_time"] == WHEN
    assert raw["body"]["review_baselines"]["main_sleep"] == record["baseline"]
    assert raw["today_reading"]["body"] == record["first_card"]
    return raw["today_reading"]


def compare(phase, case, row):
    reading = issued(ROOT / phase / (case + ".json.gz"), row)
    base, details = row["baseline"], row["details"]
    assert details["metric_id"] == "STATE-SLEEP-MAIN" and details["cutoff_time"] == WHEN
    if case in UNAVAILABLE:
        assert base["status"] == ("ambiguous_main_sleep" if case == "ambiguous" else "main_sleep_not_available")
        assert not reading["body"] and not details["observations"] and not details["source_record_ids"]
        return reading
    point, = details["observations"]
    assert base == point["baseline"] and base["at"] == point["at"] and base["value"] == point["value"]
    assert base["current_source_ids"] == details["source_record_ids"]
    assert base["date"] == "2026-12-05" and base["value"] == row["inputs"].get("minutes", 225)
    assert not set(base["baseline_source_ids"]) & set(base["current_source_ids"])
    if base["status"] == "available":
        n = row["inputs"].get("days", 3)
        assert base["baseline_daily_n"] == n and base["baseline_median"] == 450
        assert len(set(base["baseline_source_ids"])) == n and len(set(base["baseline_dates"])) == n
        assert f"同源 {n} 晚" in reading["body"] and TIMES[450] in reading["body"]
    else:
        assert base["baseline_median"] is None and TIMES[450] not in reading["body"]
    text = reading["body"]
    if phase == "before":
        if case[0].isdigit():
            assert ("先确认记录是否完整" in text) == (base["value"] < 450)
        if case in {"partial", "unknown"}:
            assert "记录不完整" in text
        return reading
    assert TIMES[base["value"]] in text
    assert ("不完整" in text) == (case == "partial")
    assert ("整夜时长未知" in text) == (case == "unknown")
    assert base["episode_complete"] is row["inputs"].get("complete", True)
    if case not in {"partial", "unknown"}:
        assert not any(word in text for word in ("完整", "缺失", "缺段", "进阶", "降载", "11 月"))
    if case in {"fatigue", "pain", "state_missing", "state_unknown"}:
        assert "不疲劳" not in text
    if case in {"fatigue", "pain"}:
        assert "先处理" in reading["action"] and ("疲劳" if case == "fatigue" else "不适") in reading["action"]
    if case in {"other", "protocol"}:
        assert "协议" in text and "核对" not in text
    if case[0].isdigit():
        assert "结合热身感受核对安排" in text and "自评不疲劳" in text
    return reading


def visual(phase, case, row):
    folder = ROOT / ("browser-" + phase) / case
    rec = get(folder / "receipt.json")
    read = issued(folder / "review.json.gz", rec)
    assert rec["same_session"] and rec["read_only"] and rec["synthetic"]
    assert not rec["errors"] and not rec["real_model_calls"]
    for key in ("inputs", "first_card", "baseline"):
        assert rec[key] == row[key], (key, case, phase)
    details = (folder / "details.txt").read_text()
    assert read["body"] in (folder / "review.txt").read_text()
    assert WHEN in details and "原记录与范围" in details
    base = rec["baseline"]
    assert all(key in details for key in base["current_source_ids"])
    if base["status"] == "available":
        assert "中位数 450 min" in details
        assert all(key in details for key in base["baseline_source_ids"] + base["baseline_dates"])
    else:
        assert "中位数" not in details
    if phase == "after":
        assert ("完整性未知" in details) == (case == "unknown")
    screen = rec["screen"]
    assert not screen["badControls"] and screen["width"] + 1 >= screen["scroll"]
    assert screen["page_width"] + 1 >= screen["page_scroll"]
    for file in ("review-390.png", "details.png"):
        png = (folder / file).read_bytes()
        assert png.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack(">II", png[16:24]) == (390, 844)
        if file == "review-390.png":
            assert sha256(png).hexdigest() == screen["sha256"]


def verify():
    before, after = (get(ROOT / phase / "receipt.json") for phase in ("before", "after"))
    assert len(before) == 19 and before.keys() == after.keys()
    decisions = {3: set(), 4: set()}
    for case, row in after.items():
        assert before[case]["inputs"] == row["inputs"]
        assert before[case]["baseline"] == {k: v for k, v in row["baseline"].items() if k != "episode_complete"}
        compare("before", case, before[case])
        reading = compare("after", case, row)
        if case[0].isdigit():
            decisions[row["inputs"]["days"]].add(tuple(reading[k] for k in
                ("headline", "brief", "followup", "action", "reassess", "plan_check")))
    assert all(len(d) == 1 for d in decisions.values())
    for case in sorted(SCREENS):
        visual("before", case, before[case])
        visual("after", case, after[case])
    print("19 signed review pairs, 6 browser pairs, 24 PNGs. All offline checks passed.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for offline verification.")
    verify()
