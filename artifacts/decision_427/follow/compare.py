"""Additional U04 service histories. Use identical synthetic inputs on either checkout."""

import argparse
import json
import sqlite3
from contextlib import chdir, closing
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.followup_fixture_427 import BENCH, prepare, save
from tests.report_fixture_421 import CHEST, NEXT, WEEK_CUTOFF, issue, replay


def snapshot(repo, docs):
    actual = {}
    for name, doc in docs.items():
        frozen = load_report(repo, doc["report_id"])["markdown"].encode()
        assert frozen == doc["markdown"].encode()
        actual[name] = {
            "report": doc["report_id"],
            "cutoff": doc["cutoff_time"],
            "sha256": sha256(frozen).hexdigest(),
        }
    return actual


def entry(db, uid):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return dict(
            conn.execute(
                """
            SELECT set_uuid, revision, completion_state, started_at, ended_at, load_value,
                   load_unit, reps, rir, rest_recorded_s, rest_recorded_method
              FROM strength_set WHERE set_uuid=?""",
                (uid,),
            ).fetchone()
        )


def record(repo, source, prior, summary, doc, action, uid, latest):
    case = read_muscle_judgment(repo, doc, CHEST)
    fact = next((f for f in case["descriptive_facts"] if f["series_id"] == action["series_id"]), {})
    week = fact.get("week", {})
    result = dict(
        input=source,
        original=snapshot(repo, prior),
        current=snapshot(repo, {"week": doc})["week"],
        status=action["status"],
        series=action["series_id"],
        position=action["set_position"],
        previous=action.get("prior_observation"),
        change=action.get("baseline_revision_change"),
        prior_work_unknown=week.get("prior_work_unknown"),
        barrier=week.get("barrier"),
        pair=week.get("pair"),
        observed=action.get("followup", {}).get("record_ids"),
        historical=action.get("historical_additions"),
        active_original=entry(repo.path, uid),
        new=entry(repo.path, latest),
        reading=summary["brief"],
        focus=(
            summary["graph"]["scopes"][0].get("followup_focus") if summary.get("graph") else None
        ),
    )
    assert result["active_original"]["set_uuid"] == uid
    assert result["new"]["set_uuid"] == latest
    return result


def run(repo, key, **options):
    if key in {"before_anchor", "before_signature"}:
        seed, docs = replay(repo, key)
        doc, summary = docs[NEXT]
        action = next(a for a in summary["actions"] if a["exercise_id"] == BENCH)
        uid = action["prior_observation"]["baseline"]["id"]
        latest = seed["result"]["saved"]["exercises"][0]["sets"][0]["set_uuid"]
        return record(
            repo, {"late": key}, {"week": docs[WEEK_CUTOFF][0]}, summary, doc, action, uid, latest
        )
    meta = {k: v for k, v in options.items() if k in {"publications", "past_start", "day"}}
    args = {k: v for k, v in options.items() if k not in meta}
    pack = prepare(repo, **meta)
    prior = pack["reports"].copy()
    if key == "gap":
        prior["empty"] = issue(repo, "2026-12-06T14:00:00+08:00")[0]
    result = save(repo, pack, **args)
    uid = result["original"]["set_uuid"]
    latest = result["rows"][-1]["set_uuid"]
    capture = record(
        repo, options, prior, result["summary"], result["doc"], result["action"], uid, latest
    )
    assert capture["new"]["reps"] == result["rows"][-1]["reps"]
    return capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    target = args.output.resolve()
    assert not target.exists()
    matrices = {
        f"{int(a)}-{int(b)}-{v}": dict(past_start=a, current_start=b, last=v, rest=165)
        for a, b, v in product((False, True), (False, True), (6, 9))
    }
    for name, order in [
        ("none", []),
        ("week", ["week"]),
        ("month", ["month"]),
        ("month-week", ["month", "week"]),
        ("week-month", ["week", "month"]),
    ]:
        matrices[name] = dict(publications=order, current_start=True, last=9)
    matrices.update(
        {
            "partial": dict(last=None),
            "gap": dict(publications=["week"], day="2026-12-12", last=8),
            "number": dict(edit={"reps": 8}, last=9, current_start=True),
            "load": dict(edit={"load_value": 65}, last=9, current_start=True),
            "time": dict(edit={"started_at": None}, last=9, current_start=True),
            "before_anchor": {},
            "before_signature": {},
        }
    )
    captures = {}
    for key, options in matrices.items():
        with (
            TemporaryDirectory() as d,
            chdir(d),
            closing(Repository(Path(d) / "isolated.db")) as repo,
        ):
            result = run(repo, key, **options)
        captures[key] = result
        print(key, result["status"], result["barrier"], flush=True)
    target.write_text(json.dumps(captures, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
