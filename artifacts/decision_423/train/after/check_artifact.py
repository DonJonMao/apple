"""Verify static evidence in a train/ directory with before, after and options folders."""
import gzip
import hashlib
import json
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
summary = {}

def read(path):
    return json.loads(path.read_text())

for name, n in [("before",9), ("after",12)]:
    base = root/name
    checks = read(base/"checks.json")
    services = read(base/"service.json")
    assert len(services) == 37
    assert len(list(base.glob("*/receipt.json"))) == n
    reviews = {}
    for p in sorted(base.glob("*/receipt.json")):
        row = read(p)
        assert not row["errors"] and row["actual"] == [None] * 3, p
        signed = json.loads(gzip.decompress((p.parent/"review.json.gz").read_bytes()))
        reviews[p.parent.name] = [r["review_id"] for r in signed]
        latest = signed[-1]["today_reading"]
        excerpt = "".join(latest[k]+"\n" for k in ["action","reason","reassess"])
        assert (p.parent/"review.txt").read_text() == excerpt, p
        if "full_ui" in p.parent.name:
            assert [x["pain"] for x in row["stored_answers"] if x["pain"]] == ["denied", "reported"]
            assert row["buttons"] == int(name == "before")
            assert row["plan_after"]["load_value"] == (65 if name == "before" else 60)
            if name == "after":
                assert "暂停进阶" in row["clarified"]
                assert json.loads(row["clarified_answers"][-1]["action_scope_json"])["affected"]
        if p.parent.name.startswith("reps_") and name == "after":
            assert row["checked_without_write"] and row["adoption"][0]["plan_checked"]
            assert row["adoption"][0]["plan_before"] == row["plan_before"]
            assert row["adoption"][0]["plan_after"] == row["plan_after"]
    if name == "after": assert all(checks.values())
    summary[name] = {"services":len(services), "browser": n, "assertions":len(checks), "passed":sum(checks.values()), "failed":[k for k,v in checks.items() if not v], "review_ids":reviews}
opts = root/"options"
summary["options"] = {}
for key, glob, n in [("ui","ui/*/ui.json",9),("stale","stale/*/receipt.json",7),("repeat","repeat_*.json",2)]:
    files = sorted(opts.glob(glob))
    assert len(files) == n
    for p in files:
        row = read(p)
        assert row["passed"] and not row["errors"] and not row["model_calls"], p
        if key == "stale":
            assert len(row["refusals"]) == 1 and row["response"] == "error" and row["before"] == row["after"]
        if key == "repeat":
            assert len({c["review_id"] for c in row["cycles"]}) == 3
            assert len(row["adoptions"]) == int(row["case"] == "normal")
        if key == "ui":
            assert row["draft"] == ["57.5","9","1"]
            for view in row["views"]:
                assert not view["badControls"]
                assert hashlib.sha256((p.parent/view["file"]).read_bytes()).hexdigest() == view["sha256"]
            if row["case"] == "normal":
                assert row["second_tab_status"] == "error" and row["other_draft"] == ["53","6","0"]
            if row["case"].endswith("_met_only"):
                i = 0 if row["case"] == "first_met_only" else 1
                assert row["after"]["sets"][1-i] == row["before"]["sets"][1-i]
                assert row["after"]["sets"][i]["planned"]["load_value"] == 65
                assert len(row["after"]["adoptions"]) == row["after"]["updates"] == 1
    summary["options"][key] = [read(p)["case"] for p in files]
assert not list(root.rglob("*.sqlite*")) and not list(root.rglob("*.db"))
race=read(root/"race.json")
assert len(race)==3 and all(v["passed"] for v in race)
summary["concurrent_commands"]=[v["mode"] for v in race]
du=read(root/"double/repeat_normal.json")
assert du["passed"] and not du["errors"] and du["after"]["updates"]==1
summary["browser_double_click"]=True
migration=read(root/"compat.json")
assert migration["old_hash"]==migration["upgraded_hash"]==migration["restored_hash"]
assert migration["target_unchanged"] and migration["old_request"]["status"]=="error" and not migration["successful_plan_events"]
summary["migration_and_restore"]=True
print(json.dumps(summary,indent=2,ensure_ascii=False))
