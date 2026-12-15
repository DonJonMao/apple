"""Offline comparison of exported browser receipts. Python stdlib only, read-only."""

import hashlib
import json
import struct
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_journey(folder, width, height, after):
    evidence = read(folder / "steps.json")
    assert not evidence["errors"] and not evidence["blocked"]
    steps = {s["label"]: s for s in evidence["steps"]}
    assert len(steps) == (25 if after else 21)
    for label, step in steps.items():
        png = (folder / (label + ".png")).read_bytes()
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", png[16:24]) == (width, height)
        assert step["dims"][:3] == [width, width, width]
        assert (folder / (label + ".txt")).stat().st_size > 0
    reports = steps["25-new"]["reports"]
    assert len(reports) == 2 and reports[0]["id"] != reports[1]["id"]
    assert reports[:1] == steps["15-old"]["reports"] == steps["24-reopened"]["reports"]
    assert (
        digest(folder / "15-old.md") == digest(folder / "24-reopened.md") == reports[0]["markdown"]
    )
    assert digest(folder / "25-new.md") == reports[1]["markdown"]
    categories = [
        steps[n]["counts"]["cycle_event"]
        for n in ["02-import", "16-cycle", "17-cycle-again", "18-off"]
    ]
    assert categories == ([0, 1, 1, 1] if after else [0, 0, 0, 0])
    counts = steps["23-added-event-again"]["counts"]
    child_counts = [counts[k] for k in ["workout", "workout_statistic", "workout_event"]]
    assert child_counts == ([1, 1, 2] if after else [1, 3, 4])
    if after:
        assert all(
            word in (folder / "06-custom-weight.txt").read_text()
            for word in ["最近实测 82 kg", "日中位数 80 kg", "首末 +1 kg", "首末 -1 kg"]
        )
        assert "82 kg" not in (folder / "08-replay.txt").read_text()
        assert "1,100 步" in (folder / "09-activity.txt").read_text()
        assert "900 步" in (folder / "10-phone.txt").read_text()
        assert "体重待核对" in (folder / "20-options.txt").read_text()
        for label in ("15-old", "24-reopened", "25-new"):
            for suffix in (".md", ".txt"):
                report = (folder / (label + suffix)).read_text()
                assert "本月没有已完成的力量工作组记录" in report
                assert "跑步等运动另列在运动记录里" in report
                assert "按原计划" not in report
        assert "日中位数 79 kg" in (folder / "21-revised.txt").read_text()
        assert "80.0 kg（来源：家用秤）" in (folder / "25-new.md").read_text()
    else:
        assert "所选范围内无称重记录" in (folder / "06-custom-weight.txt").read_text()
    print(
        folder.parent.parent.name,
        folder.name,
        len(steps),
        categories,
        child_counts,
        reports[0]["markdown"],
    )


if not __debug__:
    raise SystemExit("Run without -O to check all assertions.")
for phase in ("before", "after"):
    files = root / phase / "apple"
    fixed = phase == "after"
    checks = read(files / "judge.json")
    assert all(checks.values()) == fixed
    for name in ("C", "C1440", "I", "I1440", "controls", "custom", "dates", "replay", "resume"):
        assert (files / (name + ".exit")).read_text().strip() == "0"
    for version in ("C", "C1440"):
        path = files / "Cdriver" / version
        c = read(path / "receipt.json")
        assert c["passed"] and c["completed"] and not c["errors"] and not c["blocked"]
        assert c["initial"][0][1] == 8 and c["corrected"][0][1] == 10
        assert c["initial"][0][0] == c["corrected"][0][0]
        assert c["initial"][0][-1] == c["corrected"][0][-1]
        assert [row["rir"] for row in c["rows"]] == [None, 0, 2]
        assert [
            s["counts"]["health_sample"] for s in read(path / "results.json")["states"][6:9]
        ] == [85, 86, 86]
        assert (path / "finished.png").stat().st_size > 0
    check_journey(files / "I", 390, 844, fixed)
    check_journey(files / "I1440", 1440, 900, fixed)
    if not fixed:
        assert "1 failed, 233 passed" in (files / "regression.log").read_text()
        assert "234 passed" in (files / "reordered.log").read_text()
        continue
    for suite in ("regression", "reordered"):
        assert "234 passed" in (files / (suite + "-234.log")).read_text()
        assert "239 passed" in (files / (suite + ".log")).read_text()
    for name in ("links", "W6-tests", "migration", "refresh", "apple-tests"):
        assert (files / (name + ".exit")).read_text().strip() == "0"
    detail = read(files / "links/controls.json")
    assert not detail["errors"]
    links = {row["state"]: row for row in detail["log"] if "state" in row}
    assert len(links) == 12
    for theme in ("light", "dark"):
        for action in ("normal", "hover", "focus"):
            key = "link-" + theme + "-" + action
            frame = links[key + "-border"]
            assert links[key]["ratio"] >= 4.5 and frame["borderRatio"] >= 3
            assert frame["dimensions"][3] >= 44
            if action == "focus":
                assert "solid" in frame["outline"]
    migration = read(files / "migration.json")
    for state in ("interrupted", "original", "restored"):
        assert migration[state] == migration["baseline"]
    assert migration["resolved"] == migration["reopened"]
    assert migration["resolved"]["reports"] == migration["baseline"]["reports"]
    assert sorted(migration["current"]) == [74, 79, 81]
print("C and I receipts, report hashes, migration and order checks passed.")
