"""SQL is the oracle for group identity, signed rest windows and next-issue questions."""

from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_highlight_scope_4292 import _write
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE, training_clock
from tests.report_fixture_421 import _clock


def _record(repo, *, restricted, extra):
    service = TrainingService(repo)
    with training_clock("2026-10-01T12:00:00+08:00"):
        for exercise in [BENCH, INCLINE]:
            key = "sim-" + exercise
            service.create_equipment(
                key, service.get_exercise(exercise)["equipment_type"], equipment_id=key
            )
    for n, day in enumerate([4, 11, 18]):
        t = datetime.fromisoformat(f"2026-11-{day:02}T18:00:00+08:00")
        with training_clock(t) as clock:
            sid = service.start_session(
                "实绩", started_at=t.isoformat(), session_goals={"muscle_target_ids": [CHEST]}
            )["id"]
            for ex in [BENCH, INCLINE] if extra else [BENCH]:
                limited = ex == BENCH and n == 1 and restricted
                rest = 205 if ex == BENCH and n == 1 and not restricted else 135
                reps = [10, 10, 10 - int(limited or (ex == INCLINE and n == 1))]
                list(
                    _write(
                        service,
                        sid,
                        clock,
                        ex,
                        55 if ex == BENCH else 18,
                        reps,
                        rest=rest,
                        primary=ex == BENCH,
                        limited=limited,
                        shared=False,
                        targets=None,
                    )
                )
            clock[0] += timedelta(minutes=2)
            service.end_session(sid, ended_at=clock[0].isoformat())


def _issue(repo, cutoff, **period):
    with patch("healthzip.workflows.period_report.datetime", _clock(cutoff)):
        report = create_report(
            repo,
            dict(cutoff_time=cutoff, timezone="Asia/Shanghai"),
            knowledge_root=".local/knowledge",
            **period,
        )
    opened = load_report(repo, report["report_id"])
    assert opened["markdown"].encode() == report["markdown"].encode()
    summary = read_multi_period(repo, opened, fields=("observation_summary",))[
        "observation_summary"
    ]
    assert summary["brief"]["action"] in report["markdown"]
    return report["report_id"], summary


@pytest.mark.parametrize("restricted", [False, True])
@pytest.mark.parametrize("monthly,extra", [(False, False), (True, False), (True, True)])
def test_final_check_and_next_question_use_the_same_physical_groups(
    tmp_path, monkeypatch, restricted, monthly, extra
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "source.db")) as repo:
        _record(repo, restricted=restricted, extra=extra)
        raw = [
            dict(r)
            for r in repo.rows(
                "SELECT * FROM strength_set WHERE exercise_id=? ORDER BY ended_at", (BENCH,)
            )
        ]
        assert len(raw) == 9
        slots = [3] if restricted else [2, 3]
        last = [raw[i + 2] for i in slots]
        first = [raw[i - 1] for i in slots]
        rid, s = _issue(repo, "2026-11-16T12:00:00+08:00", period="week", week_start="2026-11-09")
        if restricted:
            assert last[0]["pain_flag"] and last[0]["reps"] == 9
            assert "第 3 组" in s["brief"]["action"]
        else:
            assert [r["rest_recorded_s"] for r in first + last] == [135, 135, 205, 205]
            assert s["brief"]["action"].count("135→205") == 2
        expected = [
            [r["set_uuid"]] if restricted else [prior["set_uuid"], r["set_uuid"]]
            for prior, r in zip(first, last, strict=True)
        ]
        assert [s["evidence"][i]["refs"] for i in s["brief_links"]["action"]] == expected
        assert s["overview"]["action_refs"] == [u for pair in expected for u in pair]
        (scope,) = s["graph"]["scopes"]
        assert scope["checks"] == s["next_checks"]
        if restricted:
            (track,) = s["next_checks"][0]["tracks"]
            assert track["background"]["refs"] == [first[0]["set_uuid"]]
        assert {(f["anchor"], f["revision"]) for f in s["action_focus"]} == {
            (r["set_uuid"], r["revision"]) for r in last
        }
        options = (
            dict(period="month", report_month="2026-11")
            if monthly
            else dict(period="week", week_start="2026-11-16")
        )
        _, follow = _issue(repo, "2026-11-23T12:00:00+08:00", **options)
        actual = [a["prior_observation"] for a in follow["actions"] if a.get("prior_observation")]
        assert all(p["source_id"] == rid for p in actual)
        assert {p["baseline"]["id"] for p in actual if p["was_focus"]} == {
            r["set_uuid"] for r in last
        }
        if not monthly:
            title, separator, others = follow["brief"]["finding"].partition("同期实绩")
            assert "上次关注" in title and separator and "第 1 组" in others


@pytest.mark.parametrize("preceding", [False, True])
def test_attempts_can_be_the_only_current_records_in_several_areas(
    tmp_path, monkeypatch, preceding
):
    from tests.integration.test_attempt_relationships import BACK, PULLDOWN, _visits

    monkeypatch.chdir(tmp_path)
    tasks = [(BENCH, CHEST), (PULLDOWN, BACK)]
    history = [[(ex, target, False, {}) for ex, target in tasks]] if preceding else []
    history.append([(ex, target, True, {}) for ex, target in reversed(tasks)])
    with closing(Repository(tmp_path / "empty.db")) as repo:
        ledger = _visits(repo, history)
        _, s = _issue(
            repo,
            "2026-11-16T12:00:00+08:00",
            period="week",
            week_start="2026-11-09" if preceding else "2026-11-02",
        )
        assert s["coverage"]["recorded_work_sets"] == 0 and s["action_focus"] == []
        (action,) = s["next_checks"]
        assert action["kind"] == "safety"
        assert {(t["target_id"], *t["refs"], *t["revisions"]) for t in action["tracks"]} == {
            (target, uid, rev) for uid, rev, target, stopped in ledger if stopped
        }
        assert len(s["brief_links"]["action"]) == 2
