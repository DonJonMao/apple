"""Read replay.sh outputs. The 4.25 confirmation program is only an OLD-build check."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from shutil import copyfile


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n")


def check(old, new):
    def lines(name):
        return [
            json.loads(line)
            for line in (new / "train" / (name + ".jsonl")).read_text().splitlines()
        ]

    def cases(name):
        return {r["case"]: r for r in lines(name)}

    def progress(name):
        return " ".join(read(new / "period" / name / "progress.json")["ui"])

    def month(name):
        return (new / "period" / name / "month.md").read_text()

    def reader(name):
        return read(new / "read" / name / "reader.json")

    form = cases("form")
    for key in ("pain", "pain_old", "flag", "stop", "pain_timed", "abort_pain"):
        row = form[key]
        assert row["state"] == "stale" and row["confirmation"] == "error"
        assert not row["events"] and row["plan"] == [60, 8, 12] and row["actual"] == [None, None]
    assert form["no_reason"]["confirmation"] == "saved" and form["no_reason"]["plan"] == [65, 8, 8]
    assert (
        cases("previous")["pain"]["new"] == "error"
        and cases("previous")["no_reason"]["new"] == "saved"
    )
    assert cases("side")["switch"]["old"] == "error" and cases("side")["switch"]["fresh"] == "saved"
    sides = lines("side2")
    assert len(sides) == 4
    for row in sides:
        pos = row["order"].index(row["origin"]) + 1
        label = {"left": "左侧", "right": "右侧"}[row["origin"]]
        assert f"第 {pos} 项{label}" in row["alert"] and row["count"] == 0
    apple = read(new / "apple/ui.json")
    for key in ("meters_4001", "meters_4000", "missing_distance", "missing_distance_sync_only"):
        total = apple[key]["totals"]
        assert (total["workout_count"], total["duration_seconds"], total["energy_kcal"]) == (
            1,
            3600,
            350,
        )
    for key in ("no_stats_energy_review", "energy_review"):
        assert apple[key]["app"]["warning"] and apple[key]["app"]["radio"] == ["None"]
        total = apple[key]["totals"]
        assert total["energy_kcal"] is None and not total["body"] and total["workout_count"] == 1
    weights = read(new / "apple/weight.json")
    assert weights["uuid_only"]["pending"] == 1 and weights["different_uuid"]["pending"] == 0
    assert weights["sync_chosen_reordered"]["stats"]["streams"][0]["points"][0]["value"] == 79
    for prefix in ("", "target_"):
        for suffix in ("rise", "fall", "rise_full", "rise_rebound", "level"):
            assert "组位分化" not in month(prefix + "both_" + suffix)
        assert "组位分化" in month(prefix + "both_reverse")
        assert "最近各多做 1 次" in month(prefix + "both_rise")
        assert "最近各少做 1 次" in month(prefix + "both_fall")
    assert "6 → 12 次" in progress("order_cross") and "12 → 6 次" in progress("order_ok")
    assert "从 6 次增加到 12 次" in month("order_cross")
    for sample in ("tie_extra", "tie_extra_order", "tie_steady"):
        assert "先后不明" in progress(sample) and "先后不明" in month(sample)
        assert "12 → 6" not in progress(sample) and "6 → 12" not in progress(sample)
    assert all(s in progress("pri_stop") for s in ("10 → 11 次", "中止", "第 2 组仍待核对"))
    assert "第 2 组已有同条件新实绩" in progress("pri_resumed")
    for name, direction, check in (
        ("peak", "连续 3 次降至 9 次", "下降是否持续"),
        ("valley", "连续 2 次回升至 9 次", "回升能否保持"),
    ):
        data = reader(name)
        assert direction in data["headline"] and check in data["body"] and not data["errors"]
        assert "6 组实绩" in data["body"]
    for name in ("incline", "dense"):
        for k in (name, name + "_prior"):
            data = reader(k)
            assert "连续 4 次回落，15→8 次" in data["headline"] and "末五条" in data["body"]
            assert not data["errors"]
    assert "highlight" not in read(new / "read/two/data.json")["scope"]
    assert "多次换序" in reader("again")["headline"]
    # Offline closing now asks for an explicit choice. Its separate browser
    # driver exercises both branches and checks the receiver and backup.
    assert len(read(old / "offline/summary.json")) == 10
    return dict(
        training_form=form,
        side_ownership=sides,
        source_exercises={k: apple[k]["totals"] for k in apple},
        apple_weights={
            k: dict(pending=v["pending"], variants=v["variants"]) for k, v in weights.items()
        },
        progress={
            k: progress(k)
            for k in (
                "order_ok",
                "order_cross",
                "tie_extra",
                "tie_extra_order",
                "pri_stop",
                "pri_resumed",
            )
        },
        observations={
            p.parent.name: reader(p.parent.name)["headline"]
            for p in sorted((new / "read").glob("*/reader.json"))
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="replay.sh all on c4c7bd43")
    parser.add_argument(
        "repaired",
        type=Path,
        help="directory with train, apple, period and read folders from the repaired runs",
    )
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = check(args.base, args.repaired)
    args.output.mkdir(parents=True, exist_ok=True)
    receipts = {}
    for stage, root in (("before", args.base), ("after", args.repaired)):
        for suite in ("period", "read"):
            for doc in sorted((root / suite).glob("*/*.md")):
                dest = args.output / stage / doc.relative_to(root)
                dest.parent.mkdir(parents=True, exist_ok=True)
                copyfile(doc, dest)
                receipts[str(dest.relative_to(args.output))] = sha256(doc.read_bytes()).hexdigest()
    assert len(receipts) == 218
    for p in (args.base / "period").glob("*/progress.json"):
        assert read(p)["events"] == read(args.repaired / p.relative_to(args.base))["events"]
    for p in (args.base / "read").glob("*/data.json"):
        a, b = read(p), read(args.repaired / p.relative_to(args.base))
        assert (a["inputs"], a["prior"]) == (b["inputs"], b["prior"])
    write(args.output / "sources.json", receipts)
    write(args.output / "repaired.json", result)
    print("Verified matched inputs and saved", len(receipts), "signed originals")
