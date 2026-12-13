"""Offline evidence audit. Standard library only. No product imports, no model."""

import argparse
import gzip
import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NOTES = {
    "third": "只有第 3 组从 60 kg 改为 55 kg。第 1 组按 60 kg 记录。第 2 组上次 8 次，仍需观察。",
    "two": "第 1 组仍为 60 kg，第 2 组 55 kg、第 3 组 50 kg。第 2 组换重后即便做 10 次也应分开看。",
    "gap": "只把首组目标变为 11–13 次。上次 10 次，先确认是否有意提高下限。第 2 组回落仍需观察。",
    "opposed": "三项都做 8 次。平板余力 0→2→3，反方向的上斜 3→2→0。继续核实各自的余力和实际休息。",
    "drop": "平板从 60 kg 换到 65 kg。上斜原每只 20 kg、第 1 组从 10 次降到 8 次，仍有独立问题。",
}
BRANCHES = ("first", "both")
DATA = [("", f"{case}-{branch}") for case in NOTES for branch in BRANCHES]
DATA += [("rest/", name + "-both") for name in ("third", "drop")]
LEVEL, WAIT, CHANGE, RISE, LIMITED = (
    "observed_level",
    "awaiting_observation",
    "incompatible_conditions",
    "observed_rise",
    "observed_under_changed_conditions",
)
EXPECTED = {
    "third": (LEVEL, RISE),
    "two": (LEVEL, CHANGE),
    "gap": (LEVEL, LIMITED),
    "opposed": (LEVEL, LIMITED),
    "drop": (CHANGE, RISE),
}


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def candidate_scope(folder, case, slots, original, again, results):
    for card, path in ((original, "review.txt"), (again, "return.txt")):
        visible = (folder / path).read_text()
        projection = card["today_reading"]
        panel = projection["groups"][0]["panel"]
        assert projection["reassess"] in visible
        assert panel["load"] in visible and panel["caption"] in visible
        assert f"{panel['previous']['value']:g} 次" in visible
        assert all(
            task["sequence"] in visible and task["prompt"] in visible
            for task in projection["checks"]
        )
        if projection["alert"]:
            assert projection["alert"] in visible
    limited = [item for item in results if item["status"] == LIMITED]
    carried = [
        o["prior_observation"]
        for target in again["muscle_judgments"]
        for o in target["observation_actions"]
        if (o.get("prior_observation") or {}).get("separate_actual")
    ]
    assert len(carried) == len(limited), (folder, carried, limited)
    for item in limited:
        (prior,) = [p for p in carried if p["baseline"]["id"] == item["reference"]]
        separate = prior["separate_actual"]
        assert separate["id"] == item["new"] and separate["revision"] == item["new_revision"]
        assert separate["value"] == item["actual"] and separate["rest_seconds"] == item["rest"]
        differences = {"rest_seconds", "rest_recorded_method"}
        if case == "opposed":
            differences.add("rir")
        assert set(prior["execution_differences"]) == differences
        visible = again["today_reading"]["followup"]
        assert f"原参照 11-25 的 {item['value']:g} 次" in visible
        assert f"12-05 已记录 {item['actual']} 次" in visible and "原判断未更新" in visible
    today = original["today_reading"]
    changed = [i for i, r in enumerate(today["groups"]) if r.get("change")]
    assert changed == {"third": [2], "two": [1, 2], "gap": [], "opposed": [], "drop": [0]}[case]

    def bind(row, index):
        instance, slot = slots[index]
        assert row["set_uuid"] == slot["set_uuid"] and row["revision"] == slot["revision"]
        assert row["instance_id"] == instance["id"] and row["set_position"] == slot["set_number"]
        assert (
            row["load_value"] == slot["planned"]["load_value"]
            and row["load_basis"] == slot["planned"]["load_basis"]
        )
        assert row["records"][-1]["id"] == results[index]["reference"]
        assert row["records"][-1]["revision"] == results[index]["revision"]

    if case in ("third", "gap", "drop"):
        later = today["later_observation"]
        bind(later, 1)
        assert [p["value"] for p in later["records"]][-3:] == (
            [12, 10, 8] if case == "drop" else [10, 9, 8]
        )
        assert "回升" in today["action"] and "回升" in today["reassess"]
    elif case == "two":
        assert not today.get("later_observation")
    if case == "gap":
        opening = today["plan_comparison"]
        bind(opening, 0)
        assert (
            opening["relation"] == "below"
            and opening["lower"] - opening["records"][-1]["value"] == 1
        )
        assert "11–13" in today["action"] and "1 次" in today["action"]
    if case == "opposed":
        efforts = today["effort_observations"]
        assert len(efforts) == 2
        for i, values in enumerate(([0, 2, 3], [3, 2, 0])):
            (effort,) = [e for e in efforts if e["instance_id"] == slots[i][0]["id"]]
            bind(effort, i)
            assert effort["values"] == values == [p["rir"] for p in effort["records"]]
            assert all(p["value"] == 8 for p in effort["records"])
            assert "→".join(str(n) for n in values) in today["action"]


def inspect(folder, rest):
    case, branch = folder.name.split("-")
    both = branch == "both"
    spec = read(folder / "inputs.json")
    rec = read(folder / "receipt.json")
    assert spec["case"] == case and spec["branch"] == branch
    assert rec["synthetic"] and not rec["page_errors"]
    assert all(rec["checks"].values()), [name for name, ok in rec["checks"].items() if not ok]
    prior, current = (read(folder / key / "signature.json") for key in ("prior", "next"))
    original, again = (
        read(folder / name)["review"] for name in ("issue.json.gz", "return.json.gz")
    )
    assert original["session_id"] != again["session_id"]
    assert original["plan_revision"] == rec["plan"]["plan_revision"]
    assert again["plan_revision"] == read(folder / "return-plan.json")["plan_revision"]
    assert rec["prior_week"] == prior["report_id"] != current["report_id"] == rec["next_week"]
    assert rec["prior_week"] in json.dumps(original) and rec["next_week"] in json.dumps(again)
    for key, report in (("prior", prior), ("next", current)):
        signed = (folder / key / "report.md").read_bytes()
        for copy in ("generated", "history", *(["after-save"] if key == "prior" else [])):
            assert (folder / key / (copy + ".md")).read_bytes() == signed
        summary = report["observation_summary"]
        assert all(not text or text in signed.decode() for text in summary["brief"].values())
        assert all(
            0 <= i < len(summary["evidence"])
            for ids in summary["brief_links"].values()
            for i in ids
        )
    instances = rec["plan"]["instances"]
    slots = [(action, row) for action in instances for row in action["sets"]]
    assert len(slots) == 3
    assert [r["planned"]["load_value"] for _, r in slots] == {
        "third": [60, 60, 55],
        "two": [60, 55, 50],
        "gap": [60, 60, 60],
        "opposed": [60, 20, 4],
        "drop": [65, 20, 4],
    }[case]
    assert [slots[0][1]["planned"][k] for k in ("reps_min", "reps_max")] == (
        [11, 13] if case == "gap" else [8, 12]
    )
    for i, action in enumerate(("first", "later")):
        inst, row = slots[i]
        assert rec[action]["set"] == row["set_uuid"] and rec[action]["instance"] == inst["id"]
        assert rec[action]["expected"]["role_number"] == row["set_number"]
        assert rec[action]["expected"]["basis"] == row["planned"]["load_basis"]
        assert rec[action]["unit"] == "" and row["completion_state"] == "draft"
    return_plan = read(folder / "return-plan.json")["instances"][0]
    assert rec["return_focus"]["set"] == return_plan["sets"][0]["set_uuid"]
    assert rec["return_focus"]["instance"] == return_plan["id"]
    assert rec["return_focus"]["set"] != rec["first"]["set"]
    saved = [read(folder / "first-actual.json")]
    if both:
        saved.append(read(folder / "later-actual.json"))
    assert len(saved) == len(list(folder.glob("*-actual.json")))
    old_by_id = {p["id"]: p for p in prior["observation_summary"]["records"]}
    frozen = current["observation_summary"]
    new = {p["id"]: p for p in frozen["records"] if p["date"] == "2026-12-05"}
    ids = {row["set_uuid"] for row in saved}
    assert new.keys() == ids
    assert set(again["source_bindings"]["history_set_ids"]).issuperset(ids)
    assert again["recent_training"]["latest"]["set_uuid"] == saved[-1]["set_uuid"]
    assert all(
        row["set_uuid"] not in again["source_bindings"]["history_set_ids"]
        for _, row in slots[len(saved) :]
    )
    events = rec["finished"]["events"][len(rec["before"]["events"]) :]
    assert len([e for e in events if e["action"] == "close_session_pretraining_review"]) == 1
    assert not any(e["action"] == "issue_session_pretraining_review" for e in events)
    assert {e["entity_id"] for e in events if e["action"] == "edit_set"} == ids
    assert ids == {k for k, v in rec["finished"]["sets"].items() if rec["before"]["sets"][k] != v}
    results = []
    expected_first, expected_second = EXPECTED[case]
    statuses = [expected_first, (LIMITED if rest else expected_second) if both else WAIT, WAIT]
    for i, (instance, row) in enumerate(slots):
        (action,) = [
            a
            for a in frozen["actions"]
            if a["exercise_id"] == instance["catalog_id"]
            and a["set_position"] == row["set_number"]
            and (a.get("prior_observation") or {}).get("source_id") == prior["report_id"]
        ]
        old = action["prior_observation"]["baseline"]
        source = old_by_id[old["id"]]
        assert source["revision"] == old["revision"] and source["value"] == old["value"]
        assert (
            source["exercise_id"] == instance["catalog_id"]
            and source["set_position"] == row["set_number"]
        )
        assert action["status"] == statuses[i], (folder.name, i, action["status"], statuses[i])
        evidence = dict(
            exercise=instance["name"],
            group=row["set_number"],
            reference=source["id"],
            revision=source["revision"],
            value=source["value"],
            status=action["status"],
        )
        results.append(evidence)
        if i >= len(saved):
            assert not action.get("latest_actual") and not action.get("followup")
            continue
        entry = saved[i]
        recorded = new[row["set_uuid"]]
        uid = row["set_uuid"]
        quick = read(folder / ("first-quick.json" if i == 0 else "later-quick.json"))
        assert quick["started_at"] is None and quick["ended_at"] == entry["ended_at"]
        assert recorded["id"] == entry["set_uuid"] == action["latest_actual"]["id"]
        assert recorded["revision"] == entry["revision"] == row["revision"] + 2
        assert (
            recorded["set_position"] == row["set_number"]
            and recorded["session_exercise_id"] == instance["id"]
        )
        assert recorded["load"] == float(entry["load_value"]) == row["planned"]["load_value"]
        assert (
            recorded["load_unit"] == entry["load_unit"] == "kg"
            and recorded["value"] == entry["reps"]
        )
        assert recorded["rir"] == entry["rir"] and recorded["occurred_at"] == entry["ended_at"]
        assert (
            recorded["source_event_id"]
            == [e for e in events if e["entity_id"] == uid][-1]["event_id"]
        )
        hand = 185 if i == 1 and (rest or case not in ("third", "drop")) else None
        assert recorded["condition"]["protocol"]["rest_protocol"] == "180s"
        assert recorded["rest_seconds"] == entry["rest_recorded_s"] == hand
        assert entry["rest_recorded_method"] == ("秒表" if hand else None)
        assert entry["rest_actual_s"] == (200 if i else None)
        assert recorded["prior_completed_work_sets"] == i
        evidence.update(
            new=uid,
            new_revision=entry["revision"],
            actual=entry["reps"],
            load=recorded["load"],
            rir=recorded["rir"],
            rest=hand,
            interval=entry["rest_actual_s"],
        )
        if action["status"] == CHANGE:
            assert not action.get("followup") and source["load"] != recorded["load"]
        else:
            follow = action["followup"]
            assert follow["from_ref"]["id"] == old["id"] and follow["before"] == old["value"]
            assert follow["record_ids"] == [uid] and follow["after"] == entry["reps"]
            if action["status"] == LIMITED:
                differences = {"rest_seconds"}
                if case == "opposed":
                    differences.add("rir")
                if folder.parent.name == "after":
                    differences.add("rest_recorded_method")
                assert set(action["followup_condition_changes"]) == differences
    if folder.parent.name == "after":
        candidate_scope(folder, case, slots, original, again, results)
        if case == "drop" and not both:
            boxes = rec["return"]["boxes"]
            order = boxes['[data-testid="record-order"]']
            task = boxes['[data-testid="review-later"]']
            head = boxes['[data-testid="review-headline"]']
            record = boxes['[data-action="record-next"]']
            assert 0 < head["top"] < order["top"] < order["bottom"] < record["top"] < task["top"]
            assert record["bottom"] <= rec["return"]["viewport"]["height"]
            assert (
                "先记录杠铃平板卧推第 1 组" in order["text"] and "轮到上斜哑铃卧推" in order["text"]
            )
            assert all(t in task["text"] for t in ("上斜哑铃卧推", "第 1 组", "12→10→8"))
            assert return_plan["catalog_id"] == "psa.ex.barbell_bench_press"
            assert return_plan["sets"][0]["planned"]["load_value"] == 65
            assert (
                rec["return_focus"]["unit"] == ""
                and rec["return_focus"]["caption"] == record["text"]
            )

        if case == "drop" and both and not rest:
            task = again["today_reading"]["later_observation"]
            assert task["kind"] == "rebound" and task["sequence"] == "8→10 次"
            assert "保持" in task["prompt"] and task["records"][-1]["id"] == saved[1]["set_uuid"]
            assert "8→10 次" in (folder / "return.txt").read_text()
        if case == "third" and not both:
            action = frozen["brief"]["action"]
            assert all(k in action for k in ("第 1 组", "第 2 组", "回升"))
        finding_ids = {
            uid for i in frozen["brief_links"]["finding"] for uid in frozen["evidence"][i]["refs"]
        }
        assert ids <= finding_ids
        review_groups, return_groups = (
            read(folder / (key + "-groups.json")) for key in ("review", "return")
        )
        assert len(review_groups) == len(return_groups) == len(results)
        if not both:
            for scale in ("record-320", "record-1440", "record-390-150"):
                focus = rec[scale]
                assert [focus[k] for k in ("instance", "set", "unit")] == [
                    rec["first"][k] for k in ("instance", "set", "unit")
                ]
        for i, item in enumerate(results):
            assert item["reference"] in finding_ids, (folder, item)
            assert review_groups[i]["refs"][-1][:2] == [item["reference"], item["revision"]]
            ref = item.get("new", item["reference"])
            rev = item.get("new_revision", item["revision"])
            source_id, revision, rendered = return_groups[i]["refs"][-1]
            assert [source_id, revision] == [ref, rev] and ref in rendered
            assert (
                f"实际休息 {item['rest']} 秒" if item.get("rest") else "实际休息未填"
            ) in rendered
    geometry = read(folder / "geometry.json")
    assert set(geometry) == {"390", "390-150", "320", "1440"}
    mobile = geometry["390"]["boxes"]['[data-action="record-next"]']
    return dict(
        checks=len(rec["checks"]),
        first_button=mobile["text"],
        button_bottom=round(mobile["bottom"], 2),
        first_screen=0 <= mobile["top"] < mobile["bottom"] <= 844,
        groups=results,
    )


def additional():
    summary = {}
    for suite, count in (("replay419", 14), ("replay420", 10), ("navigation", 25)):
        receipts = [read(p) for p in (ROOT / suite).glob("*/receipt.json")]
        assert len(receipts) == count
        assert all(
            all(item["checks"].values()) and not item.get("errors") and not item.get("page_errors")
            for item in receipts
        )
        summary[suite] = {
            "scenarios": count,
            "checks": sum(len(item["checks"]) for item in receipts),
        }
    driver = read(ROOT / "reader/receipt.json")
    assert len(driver["cases"]) == 9 and driver["opposite_screens_differ"]
    assert all(all(v["checks"].values()) and not v["errors"] for v in driver["cases"].values())
    summary["reader"] = {
        "scenarios": 9,
        "checks": sum(len(v["checks"]) for v in driver["cases"].values()),
    }
    transport = read(ROOT / "controlled/receipt.json")
    assert transport["external_requests"] == 0
    attached = transport["scenarios"]["attached"]
    locked = transport["scenarios"]["locked"]
    assert attached["same_signed_facts"] and attached["draft_after_reply"]["reps"] == "6"
    assert locked["locked"] and not locked["late_explanation_visible"]
    assert attached["calls"] == locked["calls"] == ["in-memory"]
    assert attached["refresh_calls"] == ["in-memory"]
    for body in read(ROOT / "checks/contrast.json").values():
        assert all(v["ratio"] >= v["minimum"] for v in body.values())
    for case in ("before", "after", "rest"):
        folder = ROOT / "A" / case
        receipt = read(folder / "receipt.json")
        assert not receipt["console"] and not receipt["errors"] and not receipt["remote"]
        assert all(receipt["checks"].values())
        assert not any(receipt["initial"].values())
        assert read(folder / "inputs.json") == read(ROOT / "A/before/inputs.json")
        for name, h in receipt["sha256"].items():
            raw = gzip.decompress((folder / f"{name}.json.gz").read_bytes())
            assert sha256(raw).hexdigest() == h
        for shot in receipt["screens"].values():
            assert sha256((folder / shot["file"]).read_bytes()).hexdigest() == shot["sha256"]
            assert not shot["badControls"] and shot["width"] >= shot["scroll"]
        if case == "before":
            continue
        reading = read(folder / "reading.json")
        origin = read(folder / "records.json")["2026-11-25"]
        for i, g in enumerate(reading["groups"]):
            p = g["panel"]["previous"]
            assert (p["id"], p["revision"]) == (origin[i]["set_uuid"], origin[i]["revision"])
        assert reading["sleep"]["value"] == 425 and reading["sleep"]["baseline_median"] == 450
        assert reading["groups"][0]["panel"]["relation"] == "floor"
        assert receipt["partial"] == {
            "load_unit": "kg",
            "load_value": "60",
            "reps": "10",
            "rir": "",
            "rest_recorded_s": "",
        }
        changed = {
            k for k, v in receipt["finished"]["sets"].items() if receipt["before"]["sets"][k] != v
        }
        events = receipt["finished"]["events"][len(receipt["before"]["events"]) :]
        assert {r["entity_id"] for r in events if r["action"] == "edit_set"} == changed
        assert not any("apply_session_review_option" == r["action"] for r in events)
        first = read(folder / "actual-0.json")
        assert first["set_uuid"] == receipt["landing"]["set"] == reading["groups"][0]["set_uuid"]
        assert first["reps"] == 10 and first["rir"] == 2 and first["rest_recorded_s"] is None
        second = receipt["locked-0"]["set"]
        assert second == reading["groups"][1]["set_uuid"]
        assert receipt["previous_unchanged"]
        current = read(folder / "next/signature.json")["observation_summary"]
        assert {r["id"] for r in current["records"] if r["date"] == "2026-12-05"} == changed
        assert "持续回落的判断减弱" in current["brief"]["finding"]
        assert (
            (folder / "next/report.md").read_bytes()
            == (folder / "next/generated.md").read_bytes()
            == (folder / "next/history.md").read_bytes()
        )
        if case == "after":
            assert changed == {first["set_uuid"]}
            assert all(
                k in current["brief"]["finding"]
                for k in (
                    "上斜哑铃卧推第 1 组没有新记录",
                    "绳索夹胸第 1 组此前持平，本次没有新记录",
                )
            )
            assert abs(receipt["range"]["left"] - receipt["range"]["dot"]) <= 1
            assert (
                receipt["contrast"]["filter"]
                == receipt["forced"]["filter"]
                == receipt["solid"]["filter"]
                == "none"
            )
            assert receipt["motion"]["transition"] == "0s"
            assert (
                receipt["review-pair"]["focus_returned"]
                and receipt["review-later"]["focus_returned"]
            )
            assert "时刻推算 200 秒" in receipt["review-later"]["text"]
            for size in ("390", "1440"):
                for theme in ("review", "dark"):
                    screen = receipt["screens"][theme + "-" + size]
                    boxes = screen["boxes"]
                    for selector in (
                        '[data-action="record-next"]',
                        '[data-testid="review-pair"]',
                        '[data-testid="review-later"]',
                    ):
                        box = boxes[selector]
                        assert (
                            box["rendered"]
                            and 0 <= box["top"] < box["bottom"] <= screen["viewport"]["height"]
                        )
        else:
            assert changed == {first["set_uuid"], second}
            row = read(folder / "actual-1.json")
            assert (
                row["rir"] == 0
                and row["rest_recorded_s"] == 185
                and row["rest_recorded_method"] == "manual"
                and row["rest_actual_s"] == 200
            )
            assert all(
                term in current["brief"]["finding"]
                for term in ("手记 185 秒", "自报余力 2→0", "不更新原判断")
            )
    for rev in ("before", "after"):
        point = read(ROOT / "follow" / rev / "blank.json")
        assert "保持" in point["week"]["action"]
        linked = "上斜" in point["pre"]["action"] and "保持" in point["pre"]["action"]
        assert linked == (rev == "after")
    return summary


def audit(before_only=False):
    runs = {}
    for extra, name in DATA:
        for version in ["before"] if before_only else ["before", "after"]:
            path = ROOT / extra / version / name
            if version == "after":
                assert (path / "inputs.json").read_bytes() == (
                    ROOT / extra / "before" / name / "inputs.json"
                ).read_bytes()
            runs[str(path.relative_to(ROOT))] = inspect(path, bool(extra))
    print(
        f"{len(runs)} paths verified, {sum(item['checks'] for item in runs.values())} browser checks."
    )
    print(
        f"First button in 390×844 viewport: {sum(item['first_screen'] for item in runs.values())}/{len(runs)}."
    )
    return runs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-only", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    results = audit(args.before_only)
    if not args.before_only:
        extended = additional()
        print(extended)
    if args.write and not args.before_only:
        (ROOT / "verification.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False) + "\n"
        )
