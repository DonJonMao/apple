"""Reconcile synthetic signed charts with independent SQL reads, then retain selected originals."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from artifacts.decision_428.month.replay import CASES, B, X, f, scenarios

KEEP = {
    "A",
    "B",
    "D",
    "F",
    "G",
    "H",
    "J",
    "complex",
    "offset",
    "middle",
    "peak",
    "ease",
    "hard",
    "mixed",
    "contrary",
    "tired",
    "planned",
    "actual",
    "hold",
    "holdmix",
}


def read(path):
    return json.loads(path.read_text())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def compare_db(path, graph, md):
    marks = graph["marks"]
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        sets = {r["set_uuid"]: r for r in conn.execute("select * from strength_set")}
        nights = {
            f"health_sample:{r['record_id']}": r
            for r in conn.execute("select * from source_revision where table_name='health_sample'")
        }
    for uid, mark in marks.items():
        r = sets[uid]
        assert uid in md
        for key in (
            "revision",
            "session_id",
            "session_exercise_id",
            "exercise_id",
            "load_unit",
            "load_basis",
        ):
            assert r[key] == mark[key], (uid, key)
        assert float(r["load_value"]) == mark["load_value"]
        assert r["set_number"] == mark["set_position"] and r["reps"] == mark["value"]
        assert (
            json.loads(r["condition_json"])["equipment_instance_id"]
            == mark["equipment_instance_id"]
        )
        assert r["ended_at"] == mark["occurred_at"]
        assert r["rpe"] == mark["rpe"]
        if r["rir_qualifier"] == "at_least":
            assert mark["rir_interval"] == dict(lower=r["rir"], upper=None) and mark["rir"] is None
        else:
            assert mark["rir"] == r["rir"]
    for night in graph["sleep"].values():
        for rev in night["revisions"]:
            row = nights[rev["record_ref"]]
            payload = json.loads(row["payload_json"])
            assert rev["available_at"] == row["available_at"] == night["available_at"]
            assert rev["source_record_id"] == payload["source_record_id"]
            start, end = (datetime.fromisoformat(payload[k]) for k in ("start_utc", "end_utc"))
            assert end == datetime.fromisoformat(night["ended_at"])
            assert (end - start).total_seconds() == 60 * night["minutes"]
            assert [payload["source_name"], payload["device"]] == night["protocol"][:2]


def receipt(folder, name, stage, dest):
    root = folder / name
    data = read(root / "month-summary.json")
    graph = data["graph"]
    md = (root / "month.md").read_bytes()
    doc = read(root / "month.json")
    assert digest(md) == doc["sha256"] and data["brief"] == doc["brief"]
    text = md.decode()
    assert data["brief"]["finding"] in text and data["brief"]["action"] in text
    compare_db(root / ".local/healthzip.sqlite3", graph, text)
    marks = graph["marks"]
    pairs = [e for e in data["evidence"] if e["role"] == "body"]
    for e in pairs:
        assert e["metric"] == "main_sleep_minutes"
        for uid, refs, revisions in zip(
            e["refs"], e["body_refs"], e["body_revisions"], strict=True
        ):
            mark = marks[uid]
            night = graph["sleep"][mark["night"]]
            assert night["refs"] == refs and night["revisions"] == revisions
            assert datetime.fromisoformat(night["available_at"]) <= datetime.fromisoformat(
                mark["set_started_at"]
            )
    assert sum(len(r["pairs"]) for s in graph["scopes"] for r in s["rows"]) == len(pairs)
    assert read(root / "input.json") == scenarios(name)
    doc.update(
        characters=len(text),
        brief_characters=sum(map(len, doc["brief"].values())),
        no_plan_repetitions=text.count("未选择适用的当前计划"),
        chart_originals=len(marks),
        period_originals=len(data["records"]),
        body_pairs=len(pairs),
        nights=len(graph["sleep"]),
        evidence_links=len(data["evidence"]),
    )
    if name in KEEP:
        path = dest / "reports" / stage / (name + ".md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(md)
        doc["markdown"] = str(path.relative_to(dest))
    scope = graph["scopes"][0]
    if name in ("A", "complex", "middle", "contrary", "tired", "offset", "hold", "holdmix"):
        doc["action_originals"] = [
            dict(
                uid=uid,
                **{
                    k: marks[uid][k]
                    for k in (
                        "exercise_id",
                        "set_position",
                        "revision",
                        "date",
                        "value",
                        "session_exercise_id",
                    )
                },
            )
            for uid in scope["action_refs"]
        ]
        doc["body_example"] = next(
            (e for e in pairs if set(e["refs"]) & set(scope["action_refs"])), None
        )
    if stage == "new":
        if name in [*"ABCDEFGHIJ", "complex"]:
            bench = next(t for t in scope["tables"] if t["exercise_id"] == B)
            assert [r["total"] for r in bench["rows"]] == [32] * 5 and bench["delta"] == [
                3,
                0,
                -1,
                -2,
            ]
            assert all(k in data["brief"]["finding"] for k in ("平板卧推", "32 次", "24→26", "8→6"))
        if name == "complex":
            assert {
                (marks[i]["exercise_id"], marks[i]["set_position"]) for i in scope["action_refs"]
            } == {(B, 4), (X, 1)}
        if name in ("hold", "holdmix"):
            slots = (
                ("首组 8→7", "第 2 组 8→11", "第 3 组 8→6")
                if name == "hold"
                else ("第 2 组 8→6", "第 3 组 8→10", "仅 1 场")
            )
            assert all(k in data["brief"]["finding"] for k in (*slots, "32 次"))
    return doc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--holdouts", action="store_true")
    args = parser.parse_args()
    dest = args.out.resolve()
    out = {}
    inputs = {}
    for name in [*CASES, *(("hold", "holdmix") if args.holdouts else ())]:
        entry = out[name] = {}
        inputs[name] = scenarios(name)
        if name in CASES:
            entry["old"] = receipt(args.old.resolve(), name, "old", dest)
        entry["new"] = receipt(args.new.resolve(), name, "new", dest)
        if name in CASES:
            for key in (
                "chart_originals",
                "period_originals",
                "body_pairs",
                "nights",
                "evidence_links",
            ):
                assert entry["old"][key] == entry["new"][key], (name, key)
    assert out["I"]["new"]["brief"] == out["A"]["new"]["brief"]
    assert out["unrelated"]["new"]["brief"] == out["equal"]["new"]["brief"]
    f.save(dest / "receipts.json", out)
    f.save(dest / "input.json", inputs)
    for stage in ("old", "new"):
        group = [row[stage] for row in out.values() if stage in row]
        print(
            stage,
            len(group),
            {
                k: sum(e[k] for e in group)
                for k in (
                    "chart_originals",
                    "period_originals",
                    "body_pairs",
                    "nights",
                    "evidence_links",
                )
            },
        )


if __name__ == "__main__":
    main()
