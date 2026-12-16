"""Validate and retain minimal red/green receipts, never the synthetic databases."""

import argparse
import json
import shutil
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path


def load(path):
    return json.loads(path.read_text())


def browser(phase, source, menus, output):
    inventory = {}
    for name, expected in {"eight": [11, 8, 7, 8], "five": [11, 8, 7, 5], "early": [11]}.items():
        session = source / name
        result = load(session / "quick.json")
        assert all(result["checks"].values())
        assert not result["errors"] and not result["remote"]
        assert result["width"] == 390
        assert [p["reps"] for p in result["rows"]] == expected
        signed = menus / name / "week-390-menu"
        target = output / "browser" / phase / name
        target.mkdir(exist_ok=True, parents=True)
        hashes = {}
        with closing(
            sqlite3.connect((signed / "signed.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            for item in result["rows"]:
                row = db.execute(
                    "SELECT * FROM strength_set WHERE set_uuid=?", (item["set_uuid"],)
                ).fetchone()
                assert all(row[key] == value for key, value in item.items())
            for kind in ("week", "month"):
                report = load(session / (kind + ".json"))
                assert db.execute(
                    "SELECT 1 FROM joint_period_report WHERE report_id=?", (report["report"],)
                ).fetchone()
                hashes[kind] = sha256((signed / ("prior-" + kind + ".md")).read_bytes()).hexdigest()
                assert hashes[kind] == report["sha256"]
        data = (signed / "download.md").read_bytes()
        assert all(data == (signed / (key + ".md")).read_bytes() for key in ("reopened", "refresh"))
        hashes["next"] = sha256(data).hexdigest()
        inventory[name] = hashes
        for path in [
            "quick.json",
            "week.json",
            "month.json",
            "focus.png",
            "finish.png",
            f"input-{len(expected)}.png",
        ]:
            shutil.copyfile(session / path, target / path)
    return inventory


def matrix(output):
    received = load(output / "replay-after.json")["follow"]
    assert len(received) == 9
    assert "首组已记 11 次" in received["early"]["brief"]["finding"]
    for key, item in received.items():
        if key == "early":
            continue
        past, current, last = map(int, key.split("-"))
        heading = item["titles"][0]["last"]
        note = item["brief"]["finding"]
        assert (
            "第 4 组" in heading and "11/26 6 次" in heading and f"12/05 记录 {last} 次" in heading
        )
        assert "顺序有变" not in note and "已恢复" not in note
        if past and current:
            assert ("实记比上次多 2 次" if last == 8 else "实记比上次少 1 次") in note
        else:
            side = "本次" if past else "上次" if current else "两次都"
            assert side + "缺组开始时刻" in note and "实记比上次" not in note
    cases = load(output / "extra-after.json")
    assert set(cases) == set(load(output / "extra-before.json")) and len(cases) == 20
    for key, item in cases.items():
        if key[0] in {"0", "1"}:
            old, now, n = map(int, key.split("-"))
            assert item["focus"]["after"] == n and item["focus"]["before"] == 7
            if old and now:
                assert item["pair"]["delta"] == n - 7
            else:
                assert item["pair"] is None and item["prior_work_unknown"]
    assert cases["none"]["previous"] is None
    for name in ["month-week", "week-month"]:
        row = cases[name]
        assert len(row["previous"]["sources"]) == 2 and len(row["observed"]) == 1
    assert cases["number"]["change"]["current"]["value"] == 8
    assert cases["load"]["change"]["current"]["load"] == 65
    assert cases["gap"]["focus"]["after"] == 8
    for key in ("before_anchor", "before_signature"):
        assert not cases[key]["observed"] and cases[key]["historical"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("before_menus", type=Path)
    parser.add_argument("after_menus", type=Path)
    args = parser.parse_args()
    matrix(args.output)
    report = {
        "before": browser("before", args.before, args.before_menus, args.output),
        "after": browser("after", args.after, args.after_menus, args.output),
    }
    (args.output / "downloads.json").write_text(json.dumps(report, indent=2) + "\n")
    print("9 supplied replays, 20 independent histories and 6 browser sessions verified.")
