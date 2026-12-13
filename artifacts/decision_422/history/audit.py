"""Read-only cross-check of synthetic service and browser receipts, standard library only."""

import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BEFORE = ROOT / "before"
AFTER = ROOT / "after"
OMIT = "fall_after_omit"
SKIP = OMIT + "_no_intermediate_week"
FILLED = "fall_after_gain"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def get(path):
    return json.loads(path.read_text())


def series(path):
    return [(v["day"], v["reps"], v["rest"], v["rir"]) for v in get(path / "timeline.json")]


def records(rows):
    fields = (
        "catalog_id",
        "set_number",
        "started_at",
        "ended_at",
        "load_basis",
        "load_value",
        "load_unit",
        "revision",
        "reps",
        "rir",
        "rest_recorded_s",
        "rest_recorded_method",
        "rest_actual_s",
        "quality_status",
        "pain_flag",
        "planned",
    )
    return [{k: p[k] for k in fields} for p in rows if p["ended_at"]]


def short():
    first = get(BEFORE / "follow/summary.json")
    last = get(AFTER / "follow/summary.json")
    assert first.keys() == last.keys() and len(last) == 14
    checks = {
        "blank": ("约定 180 秒", "最近两次实际休息均未填", "不能确定相同"),
        "now180": ("上次实际休息未填", "本次手记 180 秒"),
        "now185": ("上次实际休息未填", "本次手记 185 秒"),
        "before180": ("上次实际休息手记 180 秒", "本次未填"),
        "both180": ("最近两次实际休息均为手记 180 秒",),
        "changed185": ("手记 180 秒", "手记 185 秒"),
        "same_value_different_method": ("手记 180 秒", "计时器 180 秒", "休息记录方式不同"),
        "rir_and_rest": ("上次实际休息未填", "本次手记 185 秒", "自报余力 2→0 次"),
        "rir_only": ("实际休息均未填", "自报余力 2→0 次"),
        "front65": ("上斜哑铃卧推", "8→10 次"),
        "front50": ("上斜哑铃卧推", "8→10 次"),
        "rebound_lost": ("8→10→8 次", "末次少 2 次"),
        "rebound_held": ("8→10→10 次", "末次持平"),
        "rebound_again": ("10→8→10 次", "末次多 2 次"),
    }
    for case, v in last.items():
        a = first[case]
        assert a["data"] == v["data"], case
        assert [{k: p for k, p in x.items() if k != "set_uuid"} for x in a["actuals"]] == [
            {k: p for k, p in x.items() if k != "set_uuid"} for x in v["actuals"]
        ], case
        for root, s in ((BEFORE, a), (AFTER, v)):
            detail = get(root / "follow" / f"{case}.json")
            assert detail["reopened"] and detail["actuals"] == s["actuals"]
            assert s["week"]["action"] in (root / "follow" / f"{case}.md").read_text()
            assert s["next"]["action"] == detail["pre"]["action"]
        assert all(term in v["week"]["finding"] for term in checks[case]), case
        if case in ("front50", "front65", "blank", "rebound_again"):
            assert all(
                term in v["next"]["action"] for term in ("上斜", "8→10 次", "看这次回升能否保持")
            ), case
        if case in ("rir_only", "rir_and_rest"):
            assert "自报余力 2→0 次" in v["next"]["action"]
    assert "记不清就留空" in last["before180"]["week"]["action"]
    assert "休息待确认" not in last["both180"]["week"]["finding"]
    assert "计时器" in last["same_value_different_method"]["next"]["action"]
    return list(checks)


def chains():
    rows = {}
    for folder in sorted((AFTER / "chain").glob("*/timeline.json")):
        f = folder.parent
        name = f.name
        t = get(folder)
        assert series(f) == series(BEFORE / "chain" / name)
        assert len(t) == 3 and all(c["before"]["action"] for c in t)
        for c in t:
            if "question" in c:
                md = (f / f"{c['day']}.md").read_text()
                assert c["brief"]["action"] in md
                x = c["question"]["followup"]
                for p in [x["from_ref"], *x["history"]]:
                    assert p["set_position"] == 1 and p["load_basis"] == "per_dumbbell_kg"
                    assert p["load"] == 20 and p["load_unit"] == "kg"
                    assert f"原组 {p['id']} · 修订 {p['revision']}" in md
        month = (f / "month.md").read_text()
        month_brief = get(f / "month.json")
        assert all(
            s in month
            for s in (
                "资料可见截止 2026-12-20",
                "2026-12-05 至 2026-12-19",
                "本期 3 场、6 个已记录工作组",
                month_brief["action"],
            )
        )
        assert "杠铃平板卧推" in month and "3 场均为 11 次" in month
        q = t[-1]["question"]["followup"]
        rows[name] = {
            "status": t[-1]["status"],
            "history": [p["date"] for p in q["history"]],
            "new": [p["date"] for p in q["points"]],
            "recent": [p["value"] for p in q["recent"]],
        }
    assert len(rows) == 11
    assert rows["all_blank_fall"]["status"] == "observed_fall"
    assert rows["rise_then_hold"]["recent"] == [10, 10, 10]
    assert rows["rir_alone"]["recent"] == [10, 11, 12]
    assert rows[FILLED]["recent"] == [10, 11, 9]
    assert rows[OMIT]["recent"] == rows[SKIP]["recent"] == [9]
    assert (
        rows[OMIT]["new"] == ["2026-12-19"]
        and rows[SKIP]["new"] == rows[OMIT]["history"] == rows[SKIP]["history"]
    )
    return rows


def browsers():
    ledger = []
    seed = set()
    panels = 0
    evidence = 0
    for case in (OMIT, SKIP, FILLED):
        for stage in ("before", "after"):
            root = ROOT / ("browser-" + stage) / case
            row = get(root / "browser.json")
            seed.add(row["seed_sha256"])
            assert row["original_sha256"] == digest(BEFORE / "chain/longitudinal.py")
            assert (
                row["ledger_before"] == row["ledger_after"]
                and not row["errors"]
                and row["model_calls"] == 0
            )
            assert series(root) == series(AFTER / "chain" / case)
            for key in ("week", "month"):
                view = root / key
                meta = row[key]
                assert (
                    digest(view / "download.md")
                    == meta["download"]["sha256"]
                    == digest(root / ("month.md" if key == "month" else "2026-12-19.md"))
                )
                assert records(get(view / "raw.json")) == records(
                    get(ROOT / "browser-before" / case / key / "raw.json")
                )
                assert all(
                    (view / (w + ".png")).stat().st_size > 0
                    for w in ("390", "1440", "320", "320-150")
                )
                ledger.append(
                    dict(
                        case=case,
                        period=key,
                        version=stage,
                        open_s=round(meta["reopen_s"], 3),
                        sha256=meta["download"]["sha256"],
                    )
                )
                if stage == "before":
                    continue
                assert all(
                    meta[k]["overflow"] <= 1 for k in ("390-100", "1440-100", "320-100", "320-150")
                )
                originals = {r["set_uuid"]: r for r in get(view / "raw.json")}
                for control in (
                    ["recent", "question"]
                    if key == "week"
                    else ["track", "question", "2026-12-05", "2026-12-12", "2026-12-19"]
                ):
                    assert meta[control]["escape_focus"]
                    panels += 1
                    for item in meta[control]["records"]:
                        r = originals[item["id"]]
                        assert (
                            r["revision"] == item["revision"]
                            and r["session_exercise_id"] in item["expanded"]
                        )
                        assert (
                            f"原组 {item['id']} · 修订 {item['revision']}"
                            in (view / "download.md").read_text()
                        )
                        evidence += 1
                history = meta["question"]["records"]
                assert [originals[p["id"]]["reps"] for p in history] == [8, 10, 11, 9]
                assert [originals[p["id"]]["rest_recorded_s"] for p in history] == [
                    None,
                    185,
                    185,
                    185 if case == FILLED else None,
                ]
                assert all("上斜" in p["text"] for p in history)
                assert "11 月 25 日" in (view / "screen.txt").read_text()
                assert (
                    "多 1 次" in (view / "screen.txt").read_text()
                    and "少 2 次" in (view / "screen.txt").read_text()
                )
    assert len(seed) == 1 and len(ledger) == 12 and panels == 21 and evidence == 57
    return {
        "november_seed_sha256": next(iter(seed)),
        "dialogs": panels,
        "rows_including_repeats": evidence,
        "downloads": ledger,
    }


if __name__ == "__main__":
    originals = {
        key: digest(BEFORE / key) for key in ("chain/longitudinal.py", "follow/experiment.py")
    }
    assert all(digest(AFTER / key) == v for key, v in originals.items())
    print(
        json.dumps(
            {"scripts": originals, "short": short(), "chains": chains(), "ui": browsers()},
            ensure_ascii=False,
            indent=2,
        )
    )
