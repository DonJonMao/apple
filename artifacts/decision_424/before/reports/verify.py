"""Check original evidence, including discrepancies. No product dependencies."""

import json
import sys
from pathlib import Path

base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
count = clicks = distinct = 0
for file in sorted(base.glob("*/raw.json")):
    case = file.parent.name
    rows = json.loads(file.read_text())
    for period in ("week", "month"):
        view = json.loads(file.with_name(period + ".json").read_text())
        dialogs = json.loads(file.with_name(period + "_reader.json").read_text())[
            "dialogs"
        ]
        doc = file.with_name(period + ".md").read_text()
        count += 1
        clicks += len(dialogs)
        marks = view["graph"]["marks"]
        complete_refs = {
            ref
            for s in view["graph"]["scopes"]
            for row in s["rows"]
            for ref in row["refs"]
        }
        for row in rows:
            uid = row["set_uuid"]
            if row["completion_state"] != "aborted":
                continue
            assert uid not in complete_refs
            source = next(
                line
                for line in doc.splitlines()
                if line.startswith("- 中止组") and uid in line
            )
            assert source.endswith(" · 0 次")
            mark = marks[uid]
            assert (
                row["revision"] == mark["revision"] and not mark["comparison_eligible"]
            )
            dialog = next(d for d in dialogs if d["refs"][0] == uid)
            assert mark["value"] == row["reps"]
            key = {
                "duration": "duration_s",
                "distance": "distance_m",
                "repetitions": "reps",
            }[row["mode"]]
            if row[key] != 0 or key != "reps":
                distinct += 1
            if row["reps"] is None:
                assert "数值未填" in dialog["text"]
            else:
                assert f"{row['reps']} 次" in dialog["text"]
            if row["stop_reason"] == "volitional_failure":
                assert "原因未记录" in dialog["text"]
            print(
                case,
                period,
                row["ended_at"][:10],
                key,
                row[key],
                row["stop_reason"],
                "→",
                mark["value"],
                mark["unit"],
                mark["status"],
                "→",
                source.split(" · ")[-1],
            )
        if case == "interval":
            assert dialogs[0]["text"].count("自报余力 未填") == 2
            assert all(f"| ≥{n} |" in doc for n in (1, 2))
            if period == "month":
                assert doc.count("kg|10|未记录|") == 2
            else:
                assert all(f"|10 次|≥{n}|" in doc for n in (1, 2))
assert (count, clicks, distinct) == (14, 20, 16)
print(
    f"{count} signed outputs, {clicks} evidence dialogs, {distinct} inconsistent source lines from {distinct // 2} distinct synthetic sets."
)
