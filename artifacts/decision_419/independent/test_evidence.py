"""Check the archived independent run offline, including screens that lack a brief."""
import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text())


@pytest.mark.parametrize("version", ["before", "after"])
@pytest.mark.parametrize("period", ["week", "month"])
def test_issued_records(version, period):
    build = ROOT / version
    folder = build / period
    signed = read(folder / "signature.json")
    markdown = (folder / "report.md").read_bytes()
    assert (folder / "history.md").read_bytes() == markdown
    assert signed["reopened_equal"] and hashlib.sha256(markdown).hexdigest() == signed["sha256"]
    assert signed["cutoff_time"] == read(build / "inputs.json")["reports"][period]
    by_id = {row["id"]: row for row in read(build / "rows.json")}
    actual = read(folder / "frozen-records.json")
    assert len(by_id) == len(actual) == 6
    assert {v["set_uuid"] for v in actual} == by_id.keys()
    for row in actual:
        source = by_id[row["set_uuid"]]
        assert (row["ended_at"], row["session_id"], row["session_exercise_id"], row["revision"]) == (
            source["when"], source["session"], source["instance"], source["revision"])
        assert row["set_number"] == source["position"] and row["reps"] == source["n"]
        assert float(row["load_value"]) == source["load"] == 72.5
        assert row["load_unit"] == source["unit"] == "kg"
        assert row["user_id"] == "local" and row["rir"] == 2
        if row["set_number"] == 2:
            assert row["rest_actual_s"] == 200 and row["rest_recorded_s"] is None
            assert row["rest_derivation"]["reason"] == "derived_from_adjacent_endpoints"


def test_focus_and_reload():
    assert read(ROOT / "before/inputs.json") == read(ROOT / "after/inputs.json")
    for version, focused_position in [("before", 2), ("after", 1)]:
        build = ROOT / version
        receipt = read(build / "receipt.json")
        session = read(build / "session.json")
        assert read(build / "training/signature.json")["session_id"] == session["id"]
        sets = session["exercises"][0]["sets"]
        assert sets[focused_position - 1]["set_uuid"] in receipt["focus"]
        assert f'aria-label="重量第{focused_position}组"' in receipt["focus"]
        assert receipt["before"]["frozen_sha256"] == receipt["after"]["frozen_sha256"]
        assert receipt["before"]["strength_set"] == receipt["after"]["strength_set"] == 8
        assert receipt["reload_equal"] and receipt["real_model_calls"] == 0


def test_evidence_links():
    rows = read(ROOT / "after/rows.json")
    for item, index in [("finding", -1), ("body", -1), ("action", -1), ("other-end", -3)]:
        row = rows[index]
        text = (ROOT / f"after/week/{item}.txt").read_text()
        assert f'原组修订 {row["revision"]} · {row["id"]}' in text
        assert row["position"] == 2
        if item in ("body", "other-end"):
            assert "450→450 分钟" in text
