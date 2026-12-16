"""Recompute product results from the independent SQLite exports. Never open an application DB."""

import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median


def load(path):
    return json.loads(path.read_text())


def audit(root):
    reports = {}
    for path in sorted(root.glob("*/*-summary.json")):
        period = path.name.split("-")[0]
        raw = load(path.with_name("raw.json"))
        receipt = load(path.with_name(period + ".json"))
        data = path.with_name(period + ".md").read_bytes()
        assert receipt["sha256"] == sha256(data).hexdigest()
        s = load(path)
        key = f"{path.parent.name}/{period}"
        checks = Counter()
        graph = s.get("graph")
        if graph:
            assert graph["version"] == "working-set-graph-5"
            marks = graph["marks"]
            for uid, p in marks.items():
                x = raw[uid]
                assert (
                    x["revision"],
                    x["reps"],
                    x["session_id"],
                    x["session_exercise_id"],
                    x["ended_at"],
                ) == (
                    p["revision"],
                    p["value"],
                    p["session_id"],
                    p["session_exercise_id"],
                    p["occurred_at"],
                )
                if x["load_value"] is not None:
                    assert (
                        float(x["load_value"]) == p["load_value"]
                        and x["load_unit"] == p["load_unit"]
                    )
                checks["marks"] += 1
            for scope in graph["scopes"]:
                assert scope["action_refs"] and set(scope["action_refs"]) <= marks.keys()
                for refs in scope["finding_refs"].values():
                    assert set(refs) <= marks.keys()
                for row in scope["rows"]:
                    pair = row["last"]
                    if pair["delta"] is not None:
                        x, y = [raw[k]["reps"] for k in pair["refs"]]
                        assert (
                            pair["delta"] == y - x
                            and pair["after"] == y
                            and pair["before"] == pair["display_before"] == x
                        )
                        checks["last"] += 1
                    if period == "week" and (a := row["aligned"])["delta"] is not None:
                        i, j = a["sizes"]
                        vals = [raw[uid]["reps"] for uid in a["refs"]]
                        assert len(vals) == i + j and (median(vals[:i]), median(vals[i:])) == (
                            a["before"],
                            a["after"],
                        )
                        assert a["after"] - a["before"] == a["delta"]
                        checks["aligned"] += 1
                for table in scope.get("tables", []):
                    for entry in table["rows"]:
                        vals = [raw[r]["reps"] for r in entry["refs"]]
                        assert vals == entry["values"]
                        if entry["total"] is not None:
                            assert (
                                len(
                                    {
                                        (
                                            raw[r]["session_exercise_id"],
                                            raw[r]["load_value"],
                                            raw[r]["load_unit"],
                                        )
                                        for r in entry["refs"]
                                    }
                                )
                                == 1
                            )
                            assert entry["total"] == sum(vals)
                            checks["sums"] += 1
                        else:
                            assert entry["reason"]
                            checks["excluded"] += 1
        reports[key] = dict(checks=checks, download=receipt["sha256"])
    return reports


def semantic(root):
    def detail(name, period="month"):
        return load(root / name / (period + "-summary.json"))["graph"]["scopes"][0]

    w = detail("baseline", "week")
    assert sum(r["fold"]["last"] for r in w["rows"]) == 9 and len(w["rows"]) == 11
    assert "首组多 1 次，第 4 组少 1 次，其余 9 组持平" in w["titles"]["last"]
    assert "32 次" in w["notes"]["last"] and "没有睡得更短" in w["guide"]["sleep"]
    assert "12 个工作组均比上次多 1 次" in detail("flatfour", "week")["titles"]["last"]
    m = detail("baseline")
    bench = next(t for t in m["tables"] if "平板" in t["name"])
    assert bench["delta"] == [3, 0, -1, -2] and [r["total"] for r in bench["rows"]] == [32] * 5
    assert "24→26" in m["notes"]["month"] and "8→6" in m["notes"]["month"]
    assert [r["refs"][-1] for r in bench["rows"][-2:]] == m["action_refs"]
    for name, before, delta in [("one_wed", 12, -4), ("one", 11, -3), ("one_higher", 8, 1)]:
        row = detail(name, "week")["rows"][0]
        assert (row["last"]["delta"], row["aligned"]["before"], row["aligned"]["delta"]) == (
            -2,
            before,
            delta,
        )
    change = detail("break", "week")["rows"][0]["last"]
    assert (
        change["before"] is change["delta"] is None
        and change["display_before"] == 11
        and change["after"] == 8
    )
    for name, expect in [
        ("plateau_easier", "更轻松"),
        ("plateau_harder_stable", "更吃力"),
        ("no_progress", "未见变化"),
        ("rise_costly_last", "仍低于起点"),
        ("rise_costly_stable", "余力减少"),
    ]:
        assert expect in detail(name)["titles"]["month"]
    for name, expect in [
        ("step", "保持"),
        ("step_plateau", "余力"),
        ("step_rebound", "实际休息"),
        ("deload", "新起点"),
    ]:
        assert expect in detail(name)["guide"]["next"]
    for key, token in [("rpe", "RPE"), ("qualified", "≥")]:
        if (root / key).exists():
            a = detail(key)
            assert "5/6" in a["titles"]["month"] and token in str(a["tables"][0]["rows"][3]["rir"])
    classic = detail("m01")
    assert (
        "6 小时 45 分" in classic["guide"]["sleep"]
        and "9.5" in classic["notes"]["month"]
        and "+1.5" in classic["notes"]["month"]
    )
    assert len(classic["action_refs"]) == 4
    for name in ["incline_prior", "two_prior"]:
        top = detail(name)
        assert (
            len({ref for table in top["tables"] for row in table["rows"] for ref in row["refs"]})
            == 117
        )
        if name == "incline_prior":
            assert "第 2 组连续 4 次回落" in top["titles"]["month"]
        else:
            assert "highlight" not in top and len(top["action_refs"]) >= 4


def service(a):
    assert {k: len(v) for k, v in a.items()} == dict(week=25, month=29, pre=20, main=2, follow=9)
    for key, record in a["follow"].items():
        text = record["brief"]["finding"]
        assert "第 4 组" in record["titles"][0]["last"]
        if key == "early":
            assert "尚无新记录" in text and "首组已记 11 次" in text
        else:
            past, now, n = map(int, key.split("-"))
            assert f"12/05 记录 {n} 次" in text and "11/26 6 次" in text
            assert ("开始时刻" in text) == (not (past and now)) and "不更新原判断" in text
            if past and now:
                assert ("多 2 次" if n == 8 else "少 1 次") in text
    later = a["pre"]["different"]["later"]
    assert (
        later["set_position"] == 2
        and "5–7" in later["prompt"]
        and "看能否回升" not in later["prompt"]
    )
    assert a["main"]["baseline"]["pre"]["later"]["set_position"] == 4
    assert [a["pre"][name]["sleep_min"] for name in ["short", "chest", "nosleep"]] == [
        225,
        480,
        None,
    ]


if __name__ == "__main__":
    root, summary, out = map(Path, sys.argv[1:4])
    service(load(summary))
    semantic(root)
    results = audit(root)
    print(len(results), sum((Counter(x["checks"]) for x in results.values()), Counter()))
    out.write_text(json.dumps(results, indent=1) + "\n")
