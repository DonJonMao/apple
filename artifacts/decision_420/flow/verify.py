"""Check the paired, offline HealthZIP browser evidence with Python's standard library."""

import argparse
import gzip
import json
import struct
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOOPS = {"dropTrue", "drop_original", "triple", "triple-desktop"}
RANGES = {"bench_lower", "bench_ok"}
CASES = LOOPS | RANGES | {"manual", "draft", "pain", "fatigue"}
BASELINE = {
    "dropTrue": {
        "preserve-observation",
        "reassess",
        "view-caption",
        "secondary-signature",
        "original-group",
    },
    **{n: {"range", "compare", "confirmed-range-references"} for n in RANGES},
}


def load(path):
    return json.loads(path.read_bytes())


def verify_week(path, identity):
    issue = load(path / "signature.json")
    receipt = load(path / "receipt.json")
    raw = (path / "report.md").read_bytes()
    assert issue["report_id"] == identity == receipt["id"]
    assert receipt["read_only"] and issue["reopened_equal"]
    assert issue["sha256"] == sha256(raw).hexdigest()
    for label, file in (("download", "generated.md"), ("reopened", "history.md")):
        assert (path / file).read_bytes() == raw
        assert receipt[label]["frozen_exact"] and receipt[label]["sha256"] == issue["sha256"]
    if path.name == "prior":
        assert (path / "after-save.md").read_bytes() == raw
    for key, text in issue["observation_summary"]["brief"].items():
        if text:
            assert text.encode() in raw
            for screen in ("generated", "history"):
                assert receipt[screen]["boxes"][key]["text"] == text
    return issue["observation_summary"]


def verify_flow(path, result):
    verify_week(path / "prior", result["prior_week"])
    later = verify_week(path / "next", result["next_week"])
    before = result["before"]
    saved = result["after_confirm"]
    done = result["finished"]
    row = load(path / "recorded.json")
    identity = row["set_uuid"]
    assert identity == result["focus"]["set"]
    assert row["session_exercise_id"] == result["focus"]["instance"]
    assert saved["sets"].keys() == before["sets"].keys()
    assert {k for k, v in saved["sets"].items() if v != before["sets"][k]} == {identity}
    assert saved["sets"] == done["sets"]
    for table in (
        "training_session_exercise",
        "training_template_version",
        "training_recommendation",
        "joint_period_report",
    ):
        assert before[table] == saved[table] == done[table]
    assert before["events"] == saved["events"][: len(before["events"])]
    assert saved["events"] == done["events"][: len(saved["events"])]
    changes = done["events"][len(before["events"]) :]
    assert [e["action"] for e in changes] == [
        "close_session_pretraining_review",
        "edit_set",
        "workbench_command",
        "update_session",
        "workbench_command",
    ]
    assert changes[1]["entity_id"] == identity
    (current,) = (r for r in later["records"] if r["date"] == "2026-12-05")
    assert current["source_event_id"] == changes[1]["event_id"] and current["id"] == identity
    assert current["revision"] == row["revision"]
    assert current["value"] == row["reps"] == 9 and current["rir"] == row["rir"] == 2
    assert current["load"] == float(row["load_value"]) == (65 if path.name == "dropTrue" else 60)
    assert current["load_unit"] == row["load_unit"] == "kg"
    assert current["set_position"] == row["set_number"] == 1
    text = (path / "next" / "report.md").read_text()
    expected = ("第 2 个工作组", "第 3 个工作组") if path.name.startswith("triple") else ("上斜",)
    for term in expected:
        assert any(term in line and "待观察" in line for line in text.splitlines())


def verify_card(path, result):
    raw = gzip.decompress((path / "issue.json.gz").read_bytes())
    assert sha256(raw).hexdigest() == result["issue_sha256"]
    issue = json.loads(raw)["review"]
    signed = load(path / "signed.json")
    assert signed == {k: issue[k] for k in signed}
    assert signed["plan_revision"] == result["plan"]["plan_revision"]
    assert result["before"] == result["after_navigation"]
    card = (path / "review.txt").read_text()
    assert card == result["first_card"]
    copy = signed["today_reading"]
    for key in ("headline", "action", "brief", "followup", "reassess", "body"):
        assert not copy.get(key) or copy[key] in card
    geometry = load(path / "geometry.json")
    assert set(geometry) == {"390", "1440", "320", "390-150"}
    for width, frame in geometry.items():
        assert frame["width"] >= frame["scroll"] and frame["page_width"] >= frame["page_scroll"]
        assert not frame["badControls"]
        assert frame["boxes"]['[data-testid="session-review"]']["text"].split() == card.split()
        frame_bytes = (path / frame["file"]).read_bytes()
        assert sha256(frame_bytes).hexdigest() == frame["sha256"]
        size = struct.unpack(">II", frame_bytes[16:24])
        assert size == (int(width.split("-")[0]), 900 if width == "1440" else 844)
    for key in ("focus", "ordered", "record-320", "record-390-150", "next_focus", "handoff-entry"):
        if key not in result:
            continue
        landing = result[key]
        expected = landing["expected"]
        item = result["plan"]["instances"][expected["item"] - 1]
        target = item["sets"][expected["list_index"] - 1]
        assert item["id"] == expected["instance"] == landing["instance"]
        assert target["set_uuid"] == expected["set"] == landing["set"]
        assert item["name"] in landing["context"]["text"] and not landing["overflow"]
    if path.parent.name == "after":
        refs = {(k, r) for k, r, _ in result["history"]["sources"]}
        if path.name in RANGES:
            relation = copy["plan_comparison"]
            assert relation["set_uuid"] == result["focus"]["set"]
            assert len(relation["records"]) == 3
            assert all((r["id"], r["revision"]) in refs for r in relation["records"])
            if path.name == "bench_ok":
                assert "7–9" in card and "内" in card
            else:
                assert all(term in card for term in ("10–12", "下限", "2 次", "进阶"))
        if path.name == "dropTrue":
            observation = copy["later_observation"]
            assert (
                result["history"]["instance"]
                == observation["instance_id"]
                != result["focus"]["instance"]
            )
            assert observation["set_position"] == 1
            assert all((r["id"], r["revision"]) in refs for r in observation["records"][-2:])
            assert all(
                term in card for term in ("65 kg", "上斜", "10→8", "实际休息", "前序", "回升")
            )


def main(before_only):
    assert __debug__, "Run without -O to enable assertions"
    for replay in ("bench_ok", "bench_lower", "dropTrue", "drop_original"):
        assert (ROOT / "checks" / f"replay-{replay}.txt").read_bytes() == (
            ROOT / "before" / replay / "review.txt"
        ).read_bytes()
    for stage in ["before"] if before_only else ["before", "after"]:
        failures = total = 0
        for name in sorted(CASES):
            path = ROOT / stage / name
            assert (ROOT / "before" / name / "inputs.json").read_bytes() == (
                path / "inputs.json"
            ).read_bytes()
            result = load(path / "receipt.json")
            assert result["synthetic"] and result["case"] == name
            assert result["model_calls"] == 0 and not result["page_errors"]
            failed = {k for k, v in result["checks"].items() if v is not True}
            assert failed == (BASELINE.get(name, set()) if stage == "before" else set()), (
                stage,
                name,
                failed,
            )
            total += len(result["checks"])
            failures += len(failed)
            verify_card(path, result)
            if name in LOOPS:
                verify_flow(path, result)
            print(stage, name, len(result["checks"]), sorted(failed) or "ok")
        assert total == 429
        print(
            stage,
            f"{total - failures}/{total} checks, {len(CASES) * 4} views, {len(LOOPS)} save cycles",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-only", action="store_true")
    if not __debug__:
        parser.error("Run without -O")
    main(parser.parse_args().before_only)
