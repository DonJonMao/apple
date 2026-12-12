"""Check originals, inputs, meanings, revisions, on-screen text and read-only visits offline."""

import argparse
import gzip
import hashlib
import json
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
slots = ("headline", "brief", "action", "reason", "reassess", "followup", "body")


def load(p):
    return json.loads(p.read_bytes())


def sha(b):
    return hashlib.sha256(b).hexdigest()


def shown(t):
    return [t[f] for f in slots]


def req(t, *words):
    for w in words:
        assert w in t, (w, t)


def facts(r):
    return [
        (
            a["exercise_id"],
            a["position"],
            a["condition"]["equipment_instance_id"],
            [(s["revision"], s["target"]) for s in a["original_plan"]],
            [
                (
                    t["load_basis"],
                    t["position"],
                    [
                        (
                            p["date"],
                            p["recorded_unit"],
                            p["recorded_load"],
                            p["value"],
                            p["rir"],
                            p["revision"],
                        )
                        for p in t["points"]
                    ],
                )
                for t in a["comparison_trajectories"]
            ],
        )
        for a in r["actions"]
    ]


def verify_binding(r, x):
    (a,) = [a for a in r["actions"] if a["instance_id"] == x["instance_id"]]
    assert (
        x["exercise"] == a["exercise_name"]
        and x["equipment_instance_id"] == a["condition"]["equipment_instance_id"]
    )
    pos = x["set_position"]
    assert a["plan_work_set_ids"][pos - 1] == x["set_uuid"]
    (row,) = [p for p in a["original_plan"] if p["set_uuid"] == x["set_uuid"]]
    target = row["target"]
    assert (row["revision"], target["reps_min"], target["reps_max"]) == (
        x["revision"],
        x["lower"],
        x["upper"],
    )
    (t,) = [t for t in a["comparison_trajectories"] if t["series_id"] == x["series_id"]]
    assert not t["direction"] == "insufficient" and pos == t["position"]
    assert t["load_basis"] == target["load_basis"] == x["load_basis"]
    assert len(x["records"]) >= 2
    pts = t["points"][t["qualified_start"] :]
    for ref, p in zip(x["records"], pts[-len(x["records"]) :], strict=True):
        assert p["comparison_eligible"] and p["exercise_position"] == a["position"]
        assert float(p["recorded_load"]) == x["load_value"] == target["load_value"]
        assert p["recorded_unit"] == x["load_unit"] == target["load_unit"]
        assert all(ref[k] == p.get(k) for k in ref), ref
    if "values" in x:
        assert len({p["value"] for p in x["records"]}) == 1
        assert [p["rir"] for p in x["records"]] == x["values"] and None not in x["values"]


def audit_side(side, z=None):
    base = root / side
    d = {}
    for folder, table, field, n in [
        ("fresh", "data.json", "signed", 13),
        ("extras", "probes.json", "review", 15),
    ]:
        rows = load(base / folder / table)
        assert len(rows) == n
        if z:
            orig = json.loads(z.read("HZ419/" + folder + "/" + table))
            assert orig.keys() == rows.keys()
        for k, v in rows.items():
            receipt = v[field]
            raw = gzip.decompress((base / folder / receipt["frozen_result_json"]).read_bytes())
            r = json.loads(raw)["review"]
            assert sha(raw) == receipt["result_sha256"] and r["review_id"] == receipt["review_id"]
            t = r["today_reading"]
            assert t == receipt["today_reading"] and r["timezone"] == "Asia/Shanghai"
            assert r["cutoff_time"].startswith("2026-12-05T17:10")
            src = {k: v for k, v in v.items() if k not in ("id", "signed", "review", "week")}
            if z:
                o = orig[k][field]
                assert src == {k: v for k, v in orig[k].items() if k in src}
                assert shown(t) == shown(o["today_reading"]), k
                assert orig[k].get("week") == v.get("week")
                original = json.loads(
                    gzip.decompress(z.read("HZ419/" + folder + "/" + o["frozen_result_json"]))
                )["review"]
                assert facts(r) == facts(original)
            if side == "after":
                assert t["version"] == "pretraining-reading-3"
                for value in [
                    t.get("opening_comparison"),
                    t.get("plan_comparison"),
                    t.get("later_observation"),
                    *t["effort_observations"],
                ]:
                    if value:
                        verify_binding(r, value)
            if "week" in v:
                report = (base / folder / (k + ".md")).read_text()
                req(report, *v["week"].values())
            d[k] = (src, facts(r), t, v.get("week"))
    assert len(d) == 28
    signals = load(base / "signals/receipt.json")
    assert not signals["real_model_calls"] and len(signals["cases"]) == 9
    extras = list((base / "extras/browser").glob("*/meta.json"))
    assert len(extras) == 6
    other = load(base / "more-phones/receipt.json")
    assert not other["real_model_calls"] and len(other["cases"]) == 4
    extras.extend((base / "other-views/browser").glob("*/meta.json"))
    entries = {**signals["cases"], **other["cases"]}
    assert len(extras) == 15 and set(entries).union(p.parent.name for p in extras) == set(d)
    for k, v in entries.items():
        source = "signals" if k in signals["cases"] else "more-phones"
        assert (
            v["expected_first_workset"] == v["focused_set"] and v["unchanged"] and not v["errors"]
        )
        assert v["plan_before"] == v["plan_after"]
        assert shown(d[k][2]) == shown(v["issued"])
        pic = v["screen"]
        assert sha((base / source / k / pic["file"]).read_bytes()) == pic["sha256"]
        assert not pic["badControls"] and pic["scroll"] <= pic["width"] + 1
        req(v["visible_text"], *(d[k][2][x] for x in slots if x != "reason"))
        if z and source == "signals":
            assert shown(
                json.loads(z.read("HZ419/signals/receipt.json"))["cases"][k]["issued"]
            ) == shown(v["issued"])
    for p in extras:
        k = p.parent.name
        v = load(p)
        pic = v["picture"]
        assert not v["real_model_calls"] and shown(d[k][2]) == shown(v["issued"])
        assert sha((p.parent / pic["file"]).read_bytes()) == pic["sha256"]
        assert not pic["badControls"] and pic["scroll"] <= pic["width"] + 1
        req((p.parent / "screen.txt").read_text(), *(d[k][2][x] for x in slots if x != "reason"))
        if z and "other-views" not in p.parts:
            assert shown(
                json.loads(z.read("HZ419/extras/browser/" + k + "/meta.json"))["issued"]
            ) == shown(v["issued"])
    print(side, "28 signed reviews, 14 weekly reports, 28 browser cards, 13 record landings")
    return d


def check(z):
    before = audit_side("before", z)
    after = audit_side("after")
    assert before.keys() == after.keys()
    for k, v in before.items():
        assert v[:2] == after[k][:2], k
    old = {k: v[2] for k, v in before.items()}
    new = {k: v[2] for k, v in after.items()}
    weeks = {k: v[3] for k, v in after.items()}
    assert shown(old["bench_ok"]) == shown(old["bench_lower"])
    assert before["level_after_drop"][3] == before["level_alone"][3]
    assert all(shown(old[k]) == shown(old["steady_effort"]) for k in ("more_effort", "less_effort"))
    assert (
        "上斜" not in old["dropTrue"]["action"]
        and "先确认记录是否完整" in old["short_one_min"]["body"]
    )
    for k, rel in dict(
        bench_ok="inside",
        bench_lower="below",
        at_floor="floor",
        at_ceiling="ceiling",
        above_range="above",
        below_range="below",
        under_target="below",
        lower_range="inside",
    ).items():
        assert new[k]["plan_comparison"]["relation"] == rel
    req(new["bench_ok"]["action"], "7–9 次", "8 次在范围内")
    req(new["bench_lower"]["action"], "10–12 次", "8 次多 2 次", "确认是否有意进阶")
    req(new["in_range"]["action"], "5–7 次", "6 次在范围内", "上斜", "8–12 次")
    assert new["in_range"]["opening_comparison"]["relation"] == "inside"
    print(
        "1. Matched plan rows, target bounds, exercise identities and original load/revision references"
    )
    req(weeks["level_after_drop"]["finding"], "最近 2 场均为 6 次", "低于", "16 日的 12 次")
    req(weeks["level_alone"]["finding"], "最近 3 场均为 6 次")
    req(weeks["level_after_drop"]["action"], "回升", "实际休息", "动作执行")
    for a, b, serie in [
        ("level_after_drop", "level_after_drop_unissued", "12→6→6"),
        ("plateauTrue", "plateauFalse", "11→8→8"),
        ("turnTrue", "turnFalse", "7→12→10"),
    ]:
        assert new[a]["action"] == new[b]["action"]
        assert new[a]["source_question_ids"] and not new[b]["source_question_ids"]
        for k in [a, b]:
            req(" ".join(shown(new[k])), serie)
    print("2. Matched issued and unissued facts, distinct change before the equal tail")
    t = new["dropTrue"]
    req(t["action"], "65 kg", "新负荷", "轮到上斜", "前序完成量", "实际休息")
    req(t["followup"], "每只 20 kg", "10→8")
    req(t["reassess"], "回升", "只更新这一组")
    req(
        (root / "after/extras/browser/dropTrue/screen.txt").read_text(),
        "查看上斜哑铃卧推",
        "核对本场安排",
        "记录杠铃平板卧推第 1 组",
    )
    assert t["later_observation"]["instance_id"] != t["instance_id"] and t["plan_check"]
    assert t["later_observation"]["source_question_ids"] == t["source_question_ids"]
    print("3. Distinct changed plan, opening input, observation and follow-up question")
    for k, seq, word in [("more_effort", "3→2→0", "减少"), ("less_effort", "0→2→3", "增加")]:
        req(weeks[k]["finding"], "8 次", "自报余力", seq)
        req(new[k]["action"], "自报余力", seq, word, "实际休息")
        assert len(new[k]["effort_observations"]) == 3
    assert not new["steady_effort"]["effort_observations"]
    print("4. Exact self-reports with unchanged reps, both directions and flat control")
    for k, n, text in [
        ("short_one_min", 3, "7 小时 29 分"),
        ("normal_min", 3, "7 小时 30 分"),
        ("short_many_min", 3, "3 小时 45 分"),
        ("one_minute", 4, "7 小时 29 分"),
        ("unchanged_sleep", 4, "7 小时 30 分"),
    ]:
        b = new[k]["body"]
        req(b, text, f"{n} 晚中位数 7 小时 30 分", "热身", "单晚")
        assert "完整" not in b
    print("5. Duration independent of completeness on 3- and 4-night references")
    for k in ("M01", "M06", "ordinary", "W02", "W05", "load"):
        p = root / "regression" / k
        assert (
            (p / "report.md").read_bytes()
            == (p / "generated.md").read_bytes()
            == (p / "history.md").read_bytes()
        )
    req(
        (root / "regression/M01/generated.txt").read_text(),
        "16 日达到高点 12 次",
        "10、8 次",
        "回到月初",
    )
    req((root / "regression/M06/generated.txt").read_text(), "9→8 次", "原位置 12 次另看")
    print("6. Six downloads and history copies, mid-month maximum and order split")
    assert len(list((root / "compat").glob("**/new/*/receipt.json"))) == 9
    for f in (root / "compat").glob("**/new/*/receipt.json"):
        p = f.parent
        o = p.parents[1] / "old" / p.name
        r = load(f)
        assert r["begin"] == r["end"] == load(o / "receipt.json")["end"] and r["reads"] == 31
        assert load(o / "signature.json") == load(p / "signature.json")
        for w in (390, 1440):
            assert (p / f"history-{w}.txt").read_bytes() == (o / f"history-{w}.txt").read_bytes()
            assert (
                (p / f"history-{w}.md").read_bytes()
                == (o / "report.md").read_bytes()
                == (p / "report.md").read_bytes()
            )
    print(
        "Historical originals checked", len(list((root / "compat").glob("**/new/*/receipt.json")))
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    a = argparse.ArgumentParser()
    a.add_argument("--zip", type=Path)
    args = a.parse_args()
    if args.zip:
        assert sha(args.zip.read_bytes()) == load(root / "checks/input.json")["zip_sha256"]
        with zipfile.ZipFile(args.zip) as z:
            files = z.read("HZ419/SHA256SUMS").decode().splitlines()
            assert len(files) == 302
            for line in files:
                h, path = line.split("  ", 1)
                assert sha(z.read("HZ419/" + path)) == h
            print("ZIP and 302 original hashes verified")
            check(z)
    else:
        check(None)
