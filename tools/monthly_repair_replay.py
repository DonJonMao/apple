"""Replay the unmodified synthetic inputs from an extracted repair kit.

The reader now prints local times, disambiguated names and Chinese machine
settings. Adapt only the table decoder, retaining the old multiset assertions.
Also validate the new clock and the signed ID/revision index independently.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def decoded_row(line):
    import re

    _, when, task, load, outcome, effort, end = line.split("|")
    assert not end and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", when), line
    task = re.sub(r"（[^（）]*）(?=／)", "", task)
    if match := re.fullmatch(r"第 (\d+(?:\.\d+)?) 档", load):
        load = "器械刻度" + match[1] + " level"
    return f"|{when[:10]}|{task}|{load}|{outcome}|{effort}|"


def check_originals(text, saved):
    from collections import Counter
    from datetime import datetime
    from zoneinfo import ZoneInfo

    table = text.partition("## 关键记录")[2].partition("<details>")[0]
    actual = [line for line in table.splitlines() if line.startswith("|20")]
    expected = []
    for row in saved:
        when = datetime.fromisoformat(row["ended_at"]).astimezone(ZoneInfo("Asia/Shanghai"))
        expected.append((when.strftime("%Y-%m-%d %H:%M"), row["exercise_name"], str(row["reps"])))
        assert f"原组 {row['set_uuid']} · 修订 {row['revision']} ·" in text
    assert Counter(expected) == Counter(
        (line.split("|")[1], decoded_row(line).split("|")[2].split("／")[0], line.split("|")[4]) for line in actual
    )


def adapt(path, before, after):
    text = path.read_text()
    if text.count(before) != 1:
        raise ValueError(f"Unexpected kit format in {path.name} at {before}")
    path.write_text(text.replace(before, after))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as folder:
        scripts = Path(folder) / "scripts"
        shutil.copytree(args.kit / "scripts", scripts)
        shutil.copyfile(args.kit / "replay.py", Path(folder) / "replay.py")
        for name in ("run_month_check", "verify_rows", "cross_cases"):
            path = scripts / (name + ".py")
            path.write_text("from tools.monthly_repair_replay import decoded_row, check_originals\n" + path.read_text())
        adapt(scripts / "run_month_check.py", "sorted(keyrows)", "sorted(map(decoded_row, keyrows))")
        adapt(scripts / "cross_cases.py", "Counter(actual),", "Counter(map(decoded_row, actual)),")
        adapt(scripts / "cross_cases.py", '        overall = report["multi_period"]',
              '        check_originals(md, [r for r in records if r.get("set_uuid") in wanted])\n'
              '        overall = report["multi_period"]')
        adapt(scripts / "verify_rows.py", "actual = Counter(line for line",
              'check_originals(raw.decode(), saved)\n        actual = Counter(decoded_row(line) for line')
        env = {k: v for k, v in os.environ.items() if not k.startswith("HEALTHZIP_AI_")}
        subprocess.run([sys.executable, str(Path(folder) / "replay.py"), "--repo", str(root),
                        "--out", str(args.out.resolve())], env=env, check=True)


if __name__ == "__main__":
    main()
