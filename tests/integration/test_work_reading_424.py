"""Exercise the signed reading and question APIs with independently recorded sets."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.analytics.body_metrics import analyze_questions
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.decision_fixture_421 import (
    BENCH,
    EQUIPMENT,
    MONTH_CUTOFF,
    WEEK_CUTOFF,
    import_sleep,
    training_clock,
)
from tests.muscle_judgment_fixture import _condition
from tests.report_fixture_421 import issue
from tests.science.test_question_context import add_record


def record(repo, day, value, *, condition=None, reason=None, rir=2, load=60, hour=17):
    svc = TrainingService(repo)
    at = datetime(2026, 11, day, hour, tzinfo=datetime.fromisoformat(MONTH_CUTOFF).tzinfo)
    with training_clock(at) as clock:
        session = svc.start_session("实记", started_at=at.isoformat())
        item = svc.add_exercise(session["id"], BENCH, condition or {}, populate_sets=False)
        clock[0] += timedelta(minutes=4)
        row = svc.add_set(
            item["id"],
            actual=dict(
                set_type="work",
                completion_state="aborted" if reason else "completed",
                reps=value,
                stop_reason=reason,
                load_value=load,
                load_unit="kg",
                rir=rir,
                rir_qualifier="at_least" if rir else None,
                ended_at=clock[0].isoformat(),
            ),
        )
        clock[0] += timedelta(minutes=1)
        svc.end_session(session["id"], ended_at=clock[0].isoformat())
        return row["set_uuid"]


def questions(repo):
    return analyze_questions(
        repo,
        window_start="2026-11-01T00:00:00+08:00",
        window_end=MONTH_CUTOFF,
        cutoff_time=MONTH_CUTOFF,
        question_ids=["W1", "W2"],
    )


def machines(repo):
    key, kind, *_ = EQUIPMENT[BENCH]
    with training_clock("2026-10-01T12:00:00+08:00"):
        for k in (key, key + "-alternate"):
            TrainingService(repo).create_equipment(k, kind, equipment_id=k)


@pytest.mark.parametrize(
    "reason,value,phrase",
    [
        ("unknown", None, "次数未填"),
        ("pain", 0, "0 次"),
        ("volitional_failure", 3, "力竭"),
        ("technical_limit", 2, "动作质量受限"),
        ("fatigue", 5, "疲劳"),
        ("plan_target", 7, "达到计划目标"),
        ("target_rir", 9, "达到目标余力"),
    ],
)
def test_original_stop_has_its_measurement_and_reason(tmp_path, monkeypatch, reason, value, phrase):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "read.db")) as repo:
        machines(repo)
        for d in [21, 23]:
            record(repo, d, 11, condition=_condition(BENCH))
        uid = record(repo, 25, value, condition=_condition(BENCH), reason=reason, rir=None)
        doc, summary = issue(repo, MONTH_CUTOFF)
        (source,) = [
            r for r in doc["markdown"].splitlines() if r.startswith("- 中止组") and uid in r
        ]
        assert reason in source and phrase in source and "中止" in source
        assert ("0 次" in source) == (value == 0)
        m = summary["graph"]["marks"][uid]
        assert not m["comparison_eligible"] and m["value"] == value
        assert m["revision"] == 1 and m["raw_stop_reason"] == reason
        assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
        w1, _ = questions(repo)
        (row,) = [r for r in w1["rows"] if r["type"] == "set_pair"]
        assert row["difference"] is None and phrase in row["description"]


@pytest.mark.parametrize("alternate", [False, True])
def test_unconfirmed_observations_then_confirmed_daily_values(tmp_path, monkeypatch, alternate):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "daily.db")) as repo:
        machines(repo)
        record(repo, 18, 13)
        record(repo, 24, 9)
        record(repo, 25, 7)
        week, summary = issue(repo, WEEK_CUTOFF)
        assert "周内只有一场" not in week["markdown"]
        assert "上次实记" in week["markdown"] and "本次实记" in week["markdown"]
        assert all(r["last"]["delta"] is None for r in summary["graph"]["scopes"][0]["rows"])
        for day, reps in [(26, 11), (27, 10), (28, 8)]:
            cond = _condition(BENCH, alternate=alternate and day == 28)
            cond.pop("reference_protocol")
            record(repo, day, reps, condition=cond)
        month, summary = issue(repo, MONTH_CUTOFF)
        assert "组位分化" not in month["markdown"] and "器械 3" not in month["markdown"]
        w1, w2 = questions(repo)
        (pair,) = [r for r in w1["rows"] if r["type"] == "set_pair"]
        assert pair["difference"] == (None if alternate else -2)
        assert not w1["support"] and not w1["counterevidence"]
        assert "共 6 场" in w2["observation"] and "记录的 0 场" in w2["observation"]
        assert "最近 -2" not in w2["observation"]


def test_post_training_distinguishes_one_shared_night_and_fatigue_zero(tmp_path):
    with closing(Repository(tmp_path / "post.db")) as repo:
        record(repo, 17, 12)
        record(repo, 19, 11, hour=13)
        record(repo, 19, 9)
        before, _ = questions(repo)
        for day in [17, 20]:
            import_sleep(repo, datetime.fromisoformat(f"2026-11-{day}T18:00:00+08:00"), 400)
        add_record(repo, "subjective_log", 1, "2026-11-19T18:05:00+08:00", fatigue=0)
        after, w2 = questions(repo)
        assert [x for x in before["rows"] if x["type"] == "set_pair"] == [
            x for x in after["rows"] if x["type"] == "set_pair"
        ]
        entries = [r for r in w2["rows"] if r["type"] == "post_training"]
        assert len(entries) == 3 and sum(r["matched"] for r in entries) == 2
        assert "共 1 夜" in w2["observation"]
        assert any("60 分钟后疲劳 0" in r["description"] for r in entries)
        assert not w2["counterevidence"]


def test_month_without_work_sets_does_not_assume_inactivity_or_a_plan(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "empty.db")) as repo:
        doc, summary = issue(repo, MONTH_CUTOFF)
        brief = summary["brief"]
        assert "没有已完成的力量工作组" in brief["finding"]
        assert "原计划" not in brief["action"] and "力量训练" in brief["action"]
        assert "至少两次" in brief["update"]
        assert all(brief[key] in doc["markdown"] for key in ("finding", "action", "update"))


def test_month_counts_sessions_with_work_inside_the_window_even_at_session_boundary(tmp_path, monkeypatch):
    from healthzip.workflows.period_report import create_report
    from healthzip.workflows.report_objects import read_multi_period

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "edge.db")) as repo:
        machines(repo)
        for day in (16, 18):
            record(repo, day, 7)
        for day in (24, 25):
            record(repo, day, 9, condition=_condition(BENCH))
        # The last work set ended at 17:04. Its session ends exactly at the exclusive cutoff.
        doc = create_report(
            repo,
            dict(cutoff_time="2026-11-25T17:05:00+08:00", timezone="Asia/Shanghai", selection_context={}),
            period="month",
            report_month="2026-11",
            knowledge_root=".local/knowledge",
        )
        summary = read_multi_period(repo, doc, fields=("observation_summary",))["observation_summary"]
        assert summary["coverage"]["sessions"] == summary["coverage"]["recorded_work_sets"] == 4
        assert "窗口内结束 3 场" in doc["markdown"] and "有完成工作组的训练 4 场" in doc["markdown"]
        title = summary["graph"]["scopes"][0]["titles"]["month"]
        assert "待确认" in title and "2 场" in title
        assert "计划有安排" not in summary["brief"]["safety"]
