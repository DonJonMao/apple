"""From the extracted review folder, compare each generated key-row multiset to its input records."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path


def visit(d):
    if isinstance(d, dict):
        if {
            "set_uuid",
            "exercise_name",
            "started_at",
            "reps",
            "load_basis",
            "set_number",
            "rir",
        }.issubset(d):
            yield d
        else:
            for v in d.values():
                yield from visit(v)
    if isinstance(d, list):
        for v in d:
            yield from visit(v)


def read(p):
    return json.loads(p.read_text())


def row(x):
    basis = {
        "external_total_kg": "合计外重",
        "machine_setting": "器械刻度",
        "per_dumbbell_kg": "每只",
    }[x["load_basis"]]
    load = basis + format(float(x["load_value"]), "g") + " " + x["load_unit"]
    rir = "未记录" if x["rir"] is None else format(x["rir"], "g")
    return f"|{x['started_at'][:10]}|{x['exercise_name']}／{x['set_number']}|{load}|{x['reps']}|{rir}|"


checks = {}
for path in (Path("run1"), Path("bound1")):
    for key, v in read(path / "receipt.json").items():
        single = key.startswith("B")
        data = read(
            path / (key + "-input.json" if single else "inputs/" + key + ".json")
        )
        raw = (
            path / (key + ".md" if single else "reports/" + key + ".md")
        ).read_bytes()
        assert sha256(raw).hexdigest() == v["sha256"] and v["identical_on_reload"]
        saved = [
            item
            for item in visit(data)
            if item["started_at"].startswith(v["month"])
            and item["completion_state"] == "completed"
        ]
        wanted = Counter(row(x) for x in saved)
        front = raw.decode().partition("## 关键记录")[2].partition("<details>")[0]
        actual = Counter(line for line in front.splitlines() if line.startswith("|20"))
        assert actual == wanted, (key, wanted - actual, actual - wanted)
        checks[key] = {"rows": len(saved), "mismatches": 0, "sha256": v["sha256"]}
print(
    json.dumps(
        {
            "reports": len(checks),
            "key_rows": sum(r["rows"] for r in checks.values()),
            "cases": checks,
        },
        indent=2,
    )
)
