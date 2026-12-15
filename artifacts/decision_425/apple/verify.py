"""Read-only audit of red cases, controls, raw revisions and actual Chromium receipts."""

import json
import struct
import sys
from pathlib import Path

if not __debug__:
    raise SystemExit("Run without -O")
root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent


def load(path):
    return json.loads((root / path).read_text())


def last(matrix, key):
    return matrix[key][-1]


def valid_values(data):
    return [v for v, status in data["weight"] if status == "active"]


def verify_history(old, new):
    assert old["ledger"].items() <= new["ledger"].items()
    assert new["weight_decisions"] == old["weight_decisions"]
    assert len(new["ledger"]) == new["revisions"]
    return len(old["ledger"])


def browser(folder, width):
    result = load(folder / "browser.json")
    assert not result["errors"] and not result["blocked"]
    steps = {}
    for step in result["steps"]:
        name = step["name"]
        assert step["dimensions"] == [width] * 3, (folder, name, step["dimensions"])
        with (root / folder / (name + ".png")).open("rb") as f:
            header = f.read(24)
        assert header[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", header[16:24]) == (width, 844 if width == 390 else 900)
        text = (root / folder / (name + ".txt")).read_text()
        assert "HealthZIP" in text and "/home/" not in text and "/run/user/" not in text
        steps[name] = dict(**step, text=text)
    return steps


subset = load("final/subset.json")
assert len(subset) == 81 and set(subset.values()) == {"passed"}
before, candidate, final = [load(k + "/matrix.json") for k in ("base", "candidate", "final")]
assert len(before) == len(candidate) == len(final) == 16
for case in ("fill", "known", "conflict", "reverse", "equivalent", "zero", "no_uuid"):
    assert last(before, case)["minutes"] == 120
    assert last(final, case)["minutes"] == 60 and last(final, case)["n"] == 1
assert last(before, "unit")["kcal"][0] < 84
assert last(candidate, "invalid_stat")["kcal"] == [320]
assert "已补齐" in last(candidate, "unsupported")["receipt"]
assert last(candidate, "reaffirmed")["kcal"] == [350]
for case in ("conflict", "reverse"):
    assert last(candidate, case)["kcal"] == [None] and last(candidate, case)["activity"] == [320]
for case in ("conflict", "reverse", "unit", "no_uuid", "unsupported", "invalid_stat"):
    s = last(final, case)
    assert s["pending"] == 1 and s["kcal"] == [None] and s["activity"] == []
for case in ("identical", "fill", "known", "equivalent"):
    s = last(final, case)
    assert s["kcal"] == [350] and s["children"]["event"] == {"active": 1}
assert last(final, "zero")["kcal"] == [0]
assert last(final, "simultaneous")["n"] == 4 and last(final, "sync")["n"] == 2
assert last(final, "equivalent")["workout"][0]["other"] == [["1464.4", "kJ", None]]
for case in ("reaffirmed", "restore"):
    rows = final[case]
    assert [x["pending"] for x in rows] == [0, 1, 0, 0, 1]
    assert rows[2]["revisions"] == rows[3]["revisions"]
    assert rows[3]["kcal"] == [350] and rows[3]["activity"] == []
assert last(final, "reaffirmed")["workout"][0]["other"] == [["320", "kcal", "3"]]
for phase in (candidate, final):
    sample = phase["multiplicity"]
    assert all(
        valid_values(x) == [78, 80] and x["revisions"] == sample[2]["revisions"]
        for x in sample[2:5]
    )
    assert [x["children"]["event"]["active"] for x in sample] == [1, 1, 1, 1, 1, 2, 4]
    assert [x["children"]["statistic"]["active"] for x in sample] == [1, 1, 1, 1, 1, 1, 2]
assert before["multiplicity"][3]["children"]["event"]["active"] == 2
assert valid_values(before["multiplicity"][3]) == []
assert load("candidate/regression.json")["counts"] == dict(
    passed=1, AssertionError=7, ValueError=2, TypeError=2
)
assert load("final/regression.json")["counts"] == dict(passed=12)

a, b, c, d = [
    load(k + "/migration.json")
    for k in ("base/older", "candidate/older", "final/older", "final/from-candidate")
]
assert len(a) == len(b) == len(c) == len(d) == 7
assert b["sync"]["n"] == 2 and b["no_id"]["n"] == 2 and b["lost_unit"]["pending"] == 0
assert valid_values(b["independent"]) == [78]
rechecked = 0
for k in a:
    for old, new in ((a[k], b[k]), (a[k], c[k]), (b[k], d[k])):
        rechecked += verify_history(old, new)
        assert new["rollback_same"] and new["reopen_same"]
    for case in (c[k], d[k]):
        assert case["migration"] == "12"
        assert valid_values(case) == ([78, 82, 80] if k == "independent" else [78, 80])
        if k in ("ambiguous", "distinct"):
            assert case["n"] == 2
            if k == "ambiguous":
                assert all(w["suspected"] for w in case["workout"])
        else:
            assert case["n"] == 1 and case["minutes"] == 60
            assert case["pending"] == 1 and case["activity"] == []
            for table in case["children"].values():
                assert table["active"] == 1 and table["legacy_duplicate_unverified"] == 1
pictures = 0
for width in [390, 1440]:
    path = Path("base") / str(width)
    base = browser(path, width)
    pictures += len(base)
    assert "按 80 kg 统计（记录 2）" in base["04b-weight-after"]["text"]
    old = load(path / "signed.json")
    for phase in ("candidate", "final"):
        path = Path(phase) / str(width)
        data = browser(path, width)
        pictures += len(data)
        txt = data["04b-weight-after"]["text"]
        assert "最近实测 80 kg" in txt and "日中位数 79 kg" in txt
        assert data["04-reordered"]["revisions"] == data["03-weight"]["revisions"]
        choices = data["06-choices"]
        assert choices["disabled"] == [True] and not choices["choice"]
        assert "350 kJ（约 83.65 kcal）" in choices["text"] and "350 kcal" in choices["text"]
        assert data["07-select"]["choice"] and data["07-select"]["disabled"] == [False]
        saved = data["08-confirmed"]
        assert saved["workout"][0]["energy"] == 350 and saved["workout"][0]["state"] == "confirmed"
        assert data["09-rejected"]["revisions"] == saved["revisions"]
        changed = data["11-reopened"]
        assert changed["disabled"] == [True] and len(changed["workout"][0]["variants"]) == 3
        assert (
            data["12-replay"]["revisions"] == changed["revisions"]
            and not data["12-replay"]["disabled"]
        )
        if phase == "final":
            assert "2026/12/11 — 2026/12/11" in data["10b-date"]["text"]
            assert "所选范围内没有运动记录" in data["12a-earlier"]["text"]
        reopened = Path(phase) / ("reopen-" + str(width))
        pictures += len(browser(reopened, width))
        new = load(reopened / "signed.json")
        rechecked += verify_history(old, new)
        assert (
            old["reports"] == new["reports"]
            and old["download"] == new["download"] == new["reports"][0]["markdown"]
        )
        assert valid_values(new) == [78, 80]
print(
    json.dumps(
        dict(
            matrix_cases=16,
            subset_tests=len(subset),
            browser_screens=pictures,
            prior_revision_comparisons=rechecked,
            upgrade_runs=21,
            old_downloads=2,
            matching_redownloads=4,
            regression_cases=12,
        )
    )
)
