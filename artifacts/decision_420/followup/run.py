"""Service-only synthetic follow-up in a fresh SQLite per load."""

import gzip
import json
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_monthly_followup_handoff import _clock, _save_state
from tests.muscle_judgment_fixture import CHEST, WEEK_CUTOFF, seed_judgment_user, training_clock

NEXT = "2026-12-06T23:59:59+08:00"
HISTORY = dict(
    publication_dates=["2026-11-10", "2026-11-16", "2026-11-21", "2026-11-25"],
    bench=[8, 9, 10, 11],
    incline=[13, 12, 10, 8],
    fly=[10, 10, 10, 10],
    incline_last_after=10,
)
STATE = dict(fatigue=0, pain="denied", muscle="chest")


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def week(repo, folder, name, cutoff):
    with patch("healthzip.workflows.period_report.datetime", _clock(cutoff)):
        report = create_report(
            repo,
            dict(cutoff_time=cutoff, timezone="Asia/Shanghai", selection_context={}),
            period="week",
            knowledge_root=".local/knowledge",
        )
    rid = report["report_id"]
    payload, md = repo.one(
        "SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (rid,)
    )
    (folder / f"{name}.json.gz").write_bytes(gzip.compress(payload.encode(), mtime=0))
    (folder / f"{name}.md").write_text(md)
    loaded = load_report(repo, rid)
    assert md == report["markdown"] == loaded["markdown"]
    detail = read_multi_period(repo, loaded, fields=("observation_summary",))["observation_summary"]
    write(folder / f"{name}-summary.json", detail)
    return rid, detail


def open_session(repo, service, key, day, weight, folder):
    from tests.pretraining_fixture_419 import sign

    stamp = day + "T17:"
    with training_clock(stamp + "00:00+08:00"):
        session = service.start_session(template_id=key)
    if weight == 65:
        row = session["exercises"][0]["sets"][0]
        with training_clock(stamp + "01:00+08:00"):
            service.update_set_target(
                row["set_uuid"], {**row["planned"], "load_value": 65}, base_revision=row["revision"]
            )
    _save_state(repo, stamp + "05:00+08:00", **STATE)
    session = service.get_session(session["id"])
    review = sign(repo, session, stamp + "10:00+08:00", f"followup-{day}-{weight}")
    assert session == service.get_session(session["id"])
    (raw,) = repo.one(
        "SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review' ORDER BY rowid DESC LIMIT 1"
    )
    assert json.loads(raw)["review"] == review
    (folder / f"{day}.json.gz").write_bytes(gzip.compress(raw.encode(), mtime=0))
    write(folder / f"{day}-reading.json", review["today_reading"])
    print(
        day,
        weight,
        review["today_reading"]["action"],
        review["today_reading"]["followup"],
        flush=True,
    )
    return session, review


def run(folder, weight):
    folder.mkdir(parents=True)
    with (
        TemporaryDirectory() as tmp,
        chdir(tmp),
        closing(Repository(Path(tmp) / "local.db")) as repo,
    ):
        service = TrainingService(repo)
        seed = seed_judgment_user(repo, **HISTORY)
        key = seed["templates"][CHEST]
        before, _ = week(repo, folder, "prior", WEEK_CUTOFF)
        data, issued = open_session(repo, service, key, "2026-12-05", weight, folder)
        write(
            folder / "inputs.json",
            dict(
                history=HISTORY,
                states=STATE,
                bench_weight=weight,
                prior=before,
                session=data,
                writes=[[weight, 11], [20, 10]],
                rir=2,
                fly="untouched",
                next_cutoff=NEXT,
            ),
        )
        rows = []
        for act, load, reps, minute in zip(
            data["exercises"][:2], [weight, 20], [11, 10], [13, 18], strict=True
        ):
            row = act["sets"][0]
            t = f"2026-12-05T17:{minute}:"
            actual = dict(
                set_type="work",
                completion_state="completed",
                load_value=load,
                load_unit="kg",
                rir=2,
                reps=reps,
                started_at=t + "00+08:00",
                ended_at=t + "40+08:00",
                quality_status="acceptable",
                pain_flag=False,
            )
            with training_clock(actual["ended_at"]):
                rows.append(
                    service.edit_set(row["set_uuid"], actual, base_revision=row["revision"])
                )
        with training_clock("2026-12-05T17:25:00+08:00"):
            service.end_session(data["id"])
        done = service.get_session(data["id"])
        assert data["exercises"][2]["sets"] == done["exercises"][2]["sets"]
        write(folder / "saved.json", done)
        rid, detail = week(repo, folder, "next", NEXT)
        print(rid, detail["brief"], flush=True)
        new = [p for p in detail["records"] if p["date"] == "2026-12-05"]
        assert len(new) == 2
        for row in rows:
            (point,) = [p for p in new if p["id"] == row["set_uuid"]]
            assert point["revision"] == row["revision"] and point["set_position"] == 1
            assert point["value"] == row["reps"] and point["load"] == float(row["load_value"])
        fresh, review = open_session(repo, service, key, "2026-12-08", weight, folder)
        assert issued["today_reading"]["source_question_ids"] == [before]
        today = review["today_reading"]
        assert today["source_question_ids"] == [rid]
        assert "上斜哑铃卧推末次回升" in today["headline"] and today["headline"].count("回升") == 1
        assert (
            "第 1 组 10→8→10 次" in today["followup"]
            and "第 1 组 10→10→10 次，待观察" in today["followup"]
        )
        md = (folder / "next.md").read_text()
        assert "上斜哑铃卧推第 1 个工作组，2026-11-25 至 2026-12-05，8→10 次。这次回升" in md
        assert "绳索夹胸第 1 个工作组，还没有新记录，仍待观察" in md
        assert ("新条件另记，原条件仍待观察" if weight == 65 else "11→11 次。这次记录未变") in md
        bench, inc, fly = [a["comparison_trajectories"] for a in review["actions"]]
        assert len(bench) == (2 if weight == 65 else 1) and len(inc) == len(fly) == 1
        pair = inc[0]["points"][-2:]
        assert all(
            p["comparison_eligible"]
            and p["set_position"] == p["exercise_position"] == p["prior_completed_work_sets"] == 1
            and p["recorded_load"] == "20"
            and p["rir"] == 2
            for p in pair
        )
        assert [p["value"] for p in pair] == [8, 10] and inc[0]["load_basis"] == "per_dumbbell_kg"
        assert pair[1]["previous_actual_ref"] == pair[0]["id"]
        assert fly[0]["points"][-1]["date"] == "2026-11-25"
        for i, tracks in enumerate([bench, inc]):
            (event,) = [
                p for series in tracks for p in series["points"] if p["date"] == "2026-12-05"
            ]
            (source,) = [p for p in new if p["id"] == rows[i]["set_uuid"]]
            assert event["session_exercise_id"] == data["exercises"][i]["id"]
            assert all(
                event[k] == source[k]
                for k in ("source_event_id", "revision", "id", "value", "set_position")
            )
        write(
            folder / "checks.json",
            dict(
                synthetic=True,
                model_calls=0,
                next_report=rid,
                prior_report=before,
                verified_sources=new,
                incline_pair=pair,
                last_fly=fly[0]["points"][-1],
                next_headline=today["headline"],
            ),
        )
        assert load_review(repo, data["id"], issued["review_id"]) == issued
        assert load_report(repo, before)["markdown"] == (folder / "prior.md").read_text()
        assert load_report(repo, rid)["markdown"] == (folder / "next.md").read_text()


if __name__ == "__main__":
    for load in [65, 60]:
        run(Path(sys.argv[1]).resolve() / str(load), load)
