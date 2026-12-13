"""Offline cross-check of signed payloads, action receipts and independent expected rows."""

import gzip
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def read(f):
    return json.loads(gzip.open(f).read() if f.suffix == ".gz" else f.read_bytes())


def card(path):
    signed = read(path / "review.json.gz")["review"]
    assert signed["today_reading"] == read(path / "reading.json")
    return signed["today_reading"]


def check_report(path, rows, count):
    payload = read(path / "signature.json")
    signed = payload["observation_summary"]
    report = (path / "report.md").read_bytes()
    assert payload["reopened_equal"] and sha256(report).hexdigest() == payload["sha256"]
    assert all(x in report.decode() for x in signed["brief"].values())
    table = {p["id"]: p for p in signed["records"]}
    for ident, p in table.items():
        if ident not in rows:
            assert path.parent.name == "back-extra" and p["date"] == "2026-11-12"
            continue
        row = rows[ident]
        assert row["revision"] == p["revision"] and row["set_number"] == p["set_position"]
        assert row["catalog_id"] == p["exercise_id"] and row["reps"] == p["value"]
        assert row["rir"] == p["rir"] and row["ended_at"][:10] == p["date"]
        count["report_rows"] += 1
    if "brief_links" not in signed:
        assert path.name == "month" and "before" in path.parts
        count["legacy_month_without_role_links"] += 1
    for ids in signed.get("brief_links", {}).values():
        for i in ids:
            for ident in signed["evidence"][i]["refs"]:
                assert ident in table
                count["brief_ref_occurrences"] += 1
    if (path / "history.md").exists():
        assert report == (path / "history.md").read_bytes()
        measured = read(path / "history.json")
        assert measured["download"]["frozen_exact"]
        for k in ("390", "1440", "320", "320-150"):
            screen = measured["history-" + k]
            assert screen["overflow"] <= 1
            for field, s in signed["brief"].items():
                if s:
                    assert screen["boxes"][field]["text"] == s, (path, k, field)
            count["report_layouts"] += 1
        count["browser_downloads"] += 1
    count["reports"] += 1


def audit(path, count):
    outcome = read(path / "receipt.json")
    assert (
        all(outcome["checks"].values())
        and outcome["before"] == outcome["after"]
        and not outcome["errors"]
    )
    session = read(path / "session.json")
    ex = session["exercises"]
    row = ex[0]["sets"][0]
    assert (
        outcome["focus"]["set"] == row["set_uuid"] and outcome["focus"]["instance"] == ex[0]["id"]
    )
    assert outcome["before"]["instances"][0]["sets"][0]["revision"] == row["revision"]
    assert (
        outcome["focus"]["unit"] == ""
        and row["load_basis"] == outcome["focus"]["expected"]["basis"]
    )
    for key in ("390", "1440", "320", "320-150"):
        if key not in outcome:
            continue
        pic = outcome[key]
        assert (
            not pic["badControls"]
            and pic["width"] >= pic["scroll"]
            and pic["page_scroll"] <= pic["page_width"]
        )
        if key == "390":
            rec = pic["boxes"]['[data-action="record-next"]']
            assert 0 <= rec["top"] < rec["bottom"] <= 844 and rec["rendered"]
        count["opening_layouts"] += 1
    count["first_taps"] += 1
    actuals = read(path / "records.json")
    byid = {row["set_uuid"]: row for rows in actuals.values() for row in rows}
    signed = card(path)
    text = (path / "reading.txt").read_text()
    for key in (
        "action",
        "headline",
        "followup",
        "reassess",
        "body",
        "current_plan",
        "group_changes",
        "brief",
    ):
        assert signed.get(key, "") in text, (path, key)
    if path.name == "A":
        next_receipt = read(path / "next" / "receipt.json")
        assert next_receipt["first_locked_unchanged"] and next_receipt["earlier_markdown_unchanged"]
        saved = next_receipt["only_this_set_changed"]
        assert (
            saved["set_uuid"] == row["set_uuid"]
            and saved["reps"] == 10
            and saved["revision"] == row["revision"] + 1
        )
        assert saved["rest_recorded_s"] is None and float(saved["load_value"]) == 60
        byid[saved["set_uuid"]] = saved
        then = card(path / "next")
        assert then["source_question_ids"] == [read(path / "next" / "signature.json")["report_id"]]
        assert "上斜" in then["action"] and "回升" in then["headline"]
    for report in path.glob("*/signature.json"):
        check_report(report.parent, byid, count)
    if "groups" not in signed:
        assert path.parent.parent.name == "before"
        return
    for group in signed["groups"]:
        slot = group["set_position"]
        (action,) = [item for item in ex if item["id"] == group["instance_id"]]
        planned = action["sets"][slot - 1]
        assert (group["set_uuid"], group["revision"]) == (planned["set_uuid"], planned["revision"])
        for p in group["points"]:
            row = byid[p["id"]]
            assert row["set_number"] == slot and row["revision"] == p["revision"]
            assert row["ended_at"] == p["occurred_at"] and p["date"] == row["ended_at"][:10]
            assert row["catalog_id"] == action["catalog_id"] and p["value"] == row["reps"]
            assert (
                row["rir"] == p["rir"]
                and row["rest_recorded_s"] is None
                and p["rest_recorded_s"] is None
            )
            assert row["load_unit"] == p["recorded_unit"] and float(row["load_value"]) == float(
                p["recorded_load"]
            )
            count["original_rows"] += 1
        count["planned_sets"] += 1
    assert signed["groups"][0]["set_uuid"] == outcome["focus"]["set"]


def summary(root39, name, period):
    return read(root39 / name / period / "signature.json")["observation_summary"]


def run():
    counts = {}
    new = root / "after/new"
    old = root / "before/new"
    names = sorted(p.name for p in new.iterdir() if p.is_dir())
    assert len(names) == 39 and names == sorted(p.name for p in old.iterdir() if p.is_dir())
    for phase in (old, new):
        counts[phase.parent.name] = count = Counter()
        for name in names:
            assert (new / name / "inputs.json").read_bytes() == (
                old / name / "inputs.json"
            ).read_bytes()
            audit(phase / name, count)
    for plan, changes in {
        "base": {},
        "third": {3: 55},
        "first": {1: 55},
        "two": {2: 55, 3: 50},
        "gap": {},
        "third_pain": {3: 55},
        "third_tired": {3: 55},
    }.items():
        for name in [n for n in names if n.startswith(plan + "-")]:
            c = card(new / name)
            changed = {g["set_position"]: g for g in c["groups"] if g["change"]}
            assert changed.keys() == changes.keys()
            for pos, load in changes.items():
                assert f"{load} kg" in changed[pos]["change"] and f"第 {pos} 组" in c["action"]
            if plan in ("gap", "third"):
                assert c["later_observation"]["set_uuid"] == c["groups"][1]["set_uuid"]
                assert "10→9→8" in c["action"] and "回升" in c["reassess"]
            if plan.startswith("third_"):
                assert (
                    not c["later_observation"]
                    and "轮到" not in c["action"]
                    and "先处理当天状态" in c["action"]
                )
    for phase in (new, old):
        a = phase / "A"
        for key in ("week", "month"):
            signature = read(a / key / "signature.json")
            raw = gzip.open(a / (key + ".json.gz")).read()
            assert sha256(raw).hexdigest() == read(a / "receipt.json")["raw"][key]
            summary1 = signature["observation_summary"]
            if "brief_links" not in summary1:
                assert phase == old and key == "month"
                continue
            for role in ("finding", "body", "action"):
                allrefs = {
                    rid
                    for i in summary1["brief_links"][role]
                    for rid in summary1["evidence"][i]["refs"]
                }
                if (a / key / (role + ".txt")).exists():
                    original = (a / key / (role + ".txt")).read_text()
                    assert any(r in original for r in allrefs), (phase, key, role)
    month = summary(new, "A-month", "month")["brief"]
    for name in ("A", "A-mid", "A-wed"):
        other = summary(new, name, "month")
        for key in ("action", "body", "safety", "update"):
            assert month[key] == other["brief"][key]
        assert other["brief"]["finding"].startswith(month["finding"])
        assert other["coverage"]["recorded_work_sets"] == 18 and other["coverage"]["sessions"] == 6
    for name, period, prev, diff in (("A", "week", 11, 3), ("A-wed", "wed", 12, 4)):
        brief = summary(new, name, period)["brief"]
        assert "少 2 次" in brief["finding"] and "同期" not in brief["finding"]
        dl = (new / name / period / "report.md").read_text()
        assert f"中位数 {prev} 次" in dl and f"较上周同期低 {diff} 次" in dl
    next_week = summary(new, "A", "next")
    assert "平板卧推第 1 组已回升" in next_week["brief"]["finding"]
    assert "上斜哑铃卧推第 1 组没有新记录" in next_week["brief"]["finding"]
    assert len([r for r in next_week["records"] if r["date"] == "2026-12-05"]) == 1
    for name, seq in [
        ("back", [11, 9, 8]),
        ("back-reversed", [8, 9, 11]),
        ("back-extra", [11, 9, 8]),
    ]:
        points = card(new / name)["groups"][0]["points"]
        assert [p["value"] for p in points] == seq
        assert ("连续 2 次增加" if seq[0] == 8 else "连续 2 次回落") in summary(new, name, "week")[
            "brief"
        ]["finding"]
    assert (
        card(new / "back")["action"]
        == card(new / "back-extra")["action"]
        != card(new / "back-reversed")["action"]
    )
    result = {
        "paired_inputs": len(names),
        "cases": names,
        "checks": counts,
        "one_saved_set_only": True,
        "non_chest_counterfactuals": 3,
        "unchanged_monthly_trajectory": 4,
    }
    print(counts)
    (root / "checks/audit39.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    run()
