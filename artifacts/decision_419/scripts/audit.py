"""Offline semantic and provenance checks. No application, credentials or network needed."""
import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(file):
    return json.loads(file.read_text())


def normalize(file):
    # Preserve the full input, ordering, and all alias relationships. Only
    # UUIDs generated in different databases receive local ordinal names.
    ids = {}
    return re.sub(r'[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}',
                  lambda m: f'UUID-{ids.setdefault(m[0],len(ids))}', file.read_text())


def data(case):
    return read(ROOT/"after/web"/case/"signature.json")["observation_summary"]


def audit_projection(path):
    signed = read(path / "signature.json")
    summary = signed["observation_summary"]
    assert signed["version"] == "joint-period-report-4.19.0" and signed["view"] == "report-reading-view-7"
    assert summary["version"] == "observation-reading-5"
    claims = summary.get("brief_claims", [])
    frozen = [x for x in signed["finding_links"] if x.get("observation_role")]
    records = {x["id"]: x for x in summary["records"]}
    assert len(records) == len(summary["records"])
    for evidence, link in zip(summary["evidence"], frozen, strict=True):
        assert link["observation_role"] == evidence["role"] and link["statement"] == evidence["text"]
        assert set(evidence["refs"]) == {x["record_ref"] for x in link["observations"]}
        for row in link["observations"]:
            point = records[row["record_ref"]]
            for field in ("revision","date","local_time","occurred_at","series_id","set_position","exercise_id",
                          "session_exercise_id","session_id","available_at","source_event_id"):
                assert row[field] == point[field] and row["target_id"] == evidence["target_id"], (path, field)
            if evidence["role"] == "body":
                pos = evidence["refs"].index(point["id"])
                assert row["body_revisions"] == evidence["body_revisions"][pos]
                assert row["body_refs"] == evidence["body_refs"][pos]
    for claim in claims:
        assert claim["text"] in summary["brief"][claim["role"]] and claim["evidence"]
        for i in claim["evidence"]:
            item = summary["evidence"][i]
            assert item["series_id"] in claim["series_ids"] and item["role"] == claim["role"]
            if "metric" in claim:
                assert item["metric"] == claim["metric"]
    measure = read(path/"history.json")
    for viewport in ["history-390","history-1440","history-320","history-320-150"]:
        frame = measure[viewport]
        assert frame["overflow"] <= 1
        for role, line in summary["brief"].items():
            if not line:
                continue
            box = frame["boxes"][role]
            assert box["text"] == line and line in (path/"report.md").read_text()
            if viewport in ("history-390", "history-1440") and role != "update":
                assert box["visible"] and box["font_px"] >= 16
    for role, ids in summary.get("brief_links", {}).items():
        if ids:
            first = frozen[ids[0]]["observations"][0]
            assert f"原组修订 {first['revision']} · {first['record_ref']}" in measure[role], (path, role)
        else:
            assert role not in measure, (path, role)
    return dict(id=signed["report_id"], records=len(records), links=len(frozen), claims=len(claims),
                primary_action_end=measure["history-390"]["boxes"]["action"]["bottom"])


def main():
    out = {"scope":"isolated synthetic only", "reports":{}, "compared_inputs":{}, "downloads":0,
           "note":"Original inputs are untouched. Independent UUIDs normalized by order of first appearance."}
    for section in ["sign", "web", "training"]:
        for folder in sorted((ROOT/"before"/section).iterdir()):
            other = ROOT/"after"/section/folder.name
            assert normalize(folder/"inputs.json") == normalize(other/"inputs.json"), folder
            if section=="training":
                assert read(other/"result.json")["reload_equal"]
                screen = (other/"review.txt").read_text()
                assert "categorical" not in screen
                assert read(other/"signature.json")["today_reading"]["reassess"] in screen
        out["compared_inputs"][section]=len(list((ROOT/"before"/section).iterdir()))
    for folder in sorted((ROOT/"after/web").iterdir()):
        out["reports"][folder.name] = audit_projection(folder)
    for location in ["before", "after", "compat", "holdout", "arms", "independent", "confirmation"]:
        for original in (ROOT/location).rglob("report.md"):
            raw=original.read_bytes()
            signed=read(original.with_name("signature.json"))
            assert signed["reopened_equal"] and sha256(raw).hexdigest()==signed["sha256"]
            for download in original.parent.glob("*.md"):
                if download.name in ("report.md", "original.md"):
                    continue
                assert download.read_bytes()==raw, download
                out["downloads"]+=1
    for key in ("holdout/after","arms/after","independent/final"):
        target=ROOT/key
        for period in ["week","month"]:
            audit_projection(target/period)
        first=read(target/"session.json")["exercises"][0]["sets"][0]["set_uuid"]
        receipt=read(target/"receipt.json")
        assert first in receipt["focus"] and receipt["reload_equal"]
        assert receipt["before"]["frozen_sha256"] == receipt["after"]["frozen_sha256"]
    assert "第 2 组" in read(ROOT/"independent/final/month/signature.json")["observation_summary"]["brief"]["action"]
    for key, delta in [("W01", 4), ("W02", 3)]:
        finding=data(key)["brief"]["finding"]
        assert all(x in finding for x in ("比上次各少 2 次", f"上周同期各低 {delta} 次", "无周内走势"))
    w02=data("W02")
    assert Counter(r["record_group"] for r in w02["records"])==dict(current=3, comparison=5, context=6)
    assert w02["coverage"]["distinct_main_sleep_nights"] == 1 and w02["comparison_sleep_nights"] == 2
    assert all("上次关注" not in data(k)["brief"]["finding"] for k in ("W07","W08"))
    assert all("11 月 30 日" in data(k)["brief"]["action"] for k in ("plan1","plan12"))
    assert "9→8" in data("W05")["brief"]["finding"] and "后置" in data("W05")["brief"]["action"]
    assert "一次下降" in data("turn")["brief"]["finding"] and "连续 2 次回落" in data("drop")["brief"]["finding"]
    assert len({data(k)["brief"]["action"] for k in ("turn","drop","rise","steady","single")})==5
    for item in ["ordinary","category","free","no_protocol"]:
        assert not data(item)["targets"] and data(item)["action_groups"]
    for role in ["body","other-end"]:
        text = (ROOT/"after/web/load"/(role+".txt")).read_text()
        assert "上斜哑铃卧推" in text and "450→450 分钟" in text
    assert len({read(ROOT/"after/web/load/history.json")[name] for name in ["平板","上斜","夹胸"]})==3
    assert "第 1 个工作组（本项第 2 组）" in (ROOT/"after/web/warmup/finding.txt").read_text()
    assert read(ROOT/"confirmation/receipt.json")["same_actual"]
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
