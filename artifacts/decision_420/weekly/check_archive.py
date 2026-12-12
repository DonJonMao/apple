"""Recheck recorded evidence, actual text and navigation without running the product."""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path
from zipfile import ZipFile

CASES = ("level_after_drop", "level_alone", "more_effort", "less_effort", "steady_effort", "incline_effort")
DAYS = ("2026-11-16", "2026-11-21", "2026-11-25")
INCLINE = "psa.ex.dumbbell_incline_press"
SCREENS = ("history-390", "history-1440", "history-320", "history-320-150")


def load(path):
    return json.loads(path.read_text())


def summary(path):
    results = load(path / "checks.json")
    assert results["model_calls"] == 0 and results["before"] == results["after"]
    assert results["before"]["strength_set"] == 9
    raw = (path / "report.md").read_bytes()
    assert raw == (path / "history.md").read_bytes()
    signature = load(path / "signature.json")
    assert signature["report_id"] == results["report_id"]
    assert signature["sha256"] == results["download"]["sha256"] == hashlib.sha256(raw).hexdigest()
    card = signature["observation_summary"]["brief"]
    assert all(line in raw.decode() for line in card.values())
    inputs = load(path / "inputs.json")["originals"]
    for role in ("finding", "action"):
        actual = results[role]
        assert actual["text"] in card[role] and results["report_id"] in actual["url"]
        for day in DAYS:
            row = inputs[day][INCLINE]
            expected = f"原组修订 {row['revision']} · {row['set_uuid']}"
            record = actual["records"][day]
            assert record["available"] and record["actual"] == expected
            assert record["reps"] == row["reps"] and record["rir"] == row["rir"]
            dom = (path / f"{role}-{day}.txt").read_text()
            assert expected in dom
            assert f"{day} 18:08 · 上斜哑铃卧推 · 第 1 组" in dom
            assert f"每只20 kg × {row['reps']} 次 · RIR {row['rir']:g}" in dom
            assert (path / f"{role}-{day}.png").is_file()
    measures = load(path / "history.json")
    for key in SCREENS:
        w = int(key.split("-")[1])
        h = 900 if w == 1440 else 844
        assert struct.unpack(">II", (path / f"{key}.png").read_bytes()[16:24]) == (w, h)
        size = measures[key]
        assert size["overflow"] <= 1
        for section, line in card.items():
            block = size["boxes"][section]
            assert block["text"] == line
            assert block["font_px"] >= (23 if key.endswith("-150") else 16)
            if w >= 390:
                assert block["visible"], (key, section, block)
            checked = results["screens"][key][section]
            assert checked["horizontal_overflow"] <= 1 and checked["vertical_clip"] <= 1 and checked["hit"]
    return card


def verify(root, source):
    cards = {}
    for case in CASES:
        old, new = root / "before" / case, root / "after" / case
        assert (old / "inputs.json").read_bytes() == (new / "inputs.json").read_bytes()
        previous, current = summary(old), summary(new)
        if source and case != "incline_effort":
            with ZipFile(source) as bundle:
                original = bundle.read(f"HZ419/fresh/{case}.md").decode()
            assert all(line in original for line in previous.values())
            clean = r"(- health_sample:\d+ .*?修订 )[a-f0-9]{64}"
            same = re.sub(clean, r"\1", original) == re.sub(clean, r"\1", (old / "report.md").read_text())
            print(case, "archive brief present, remaining text outside sleep revision hash equal", same)
        print(case, "same input, both downloads, two links × three dates × two builds, four screens × two builds")
        cards[case] = current
    fall, stable = cards["level_after_drop"], cards["level_alone"]
    assert "最近 2 场均为 6 次，低于上周 16 日的 12 次" in fall["finding"]
    assert "连续" not in fall["finding"] and "回升" in fall["action"] and "不必追平" in fall["update"]
    assert "最近 3 场均为 6 次" in stable["finding"] and "常规记录" in stable["action"]
    for case, trend, direction in (("more_effort", "3→2→0", "减少"), ("less_effort", "0→2→3", "增加")):
        card = cards[case]
        assert "最近 3 场均为 8 次，自报余力 " + trend + " 次" in card["finding"]
        assert "余力" + direction in card["update"] and "实际休息" in card["action"]
        assert "不能证明" in card["update"] and "进阶" not in str(card)
    assert "常规记录" in cards["steady_effort"]["action"]
    action = cards["incline_effort"]["action"]
    assert "上斜" in action and "平板" not in action and "余力" in action
    assert "热身" in fall["safety"] and all(card["safety"] == fall["safety"] for card in cards.values())
    print("Passed. 6 input pairs, 12 issues, 12 downloads, 48 viewports and 72 original checks.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    verify(args.root, args.zip)
