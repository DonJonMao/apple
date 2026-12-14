"""Build independent V02, V04 and V07 cases through the public services."""

from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from extra import EXTRA, more
from monthly_reader_browser import seed as month_seed

from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from tests.decision_fixture_419 import seed_ordinary
from tests.decision_fixture_421 import history_session
from tests.integration.test_monthly_followup_handoff import _clock
from tests.integration.test_monthly_multibody_scope import _seed
from tests.monthly_report_v3_fixture import condition
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    EQUIPMENT,
    MONTH_CUTOFF,
    PULLDOWN,
    ROW,
    _selection,
    training_clock,
)
from tests.weekly_fixture import END, ZONE, seed_week

CASES = {
    "W09": ("V07", "空库"),
    "body": ("V07", "仅身体记录"),
    "W08": ("V07", "仅历史训练"),
    "W10": ("V07", "仅一条本期实绩"),
    "W02": ("V07", "未选下次计划"),
    "ordinary": ("V07", "未声明练哪个部位"),
    "no_rir": ("V07", "自报余力均未填"),
    "zero_rir": ("V07", "最近一次自报余力为 0"),
    "zero_reps": ("V07", "实际 0 次，中止组"),
    "M06": ("V02", "上斜从第二项移到第三项"),
    "load": ("V02", "平板 60→65→60 kg"),
    "same_day_reversal": ("V02", "同日早上 10 次，傍晚 7 次"),
    "W06": ("V04", "胸背错峰，睡眠不能借用"),
    "third_target_counterexample": ("V04", "胸背回落，肩部相反"),
    "duplicate_compound": ("V04", "同一动作映射胸和肩，合计组数去重"),
    "pull_week": ("V04", "下拉两组相反，周报"),
    "pull_month": ("V04", "下拉两组相反，月报"),
    "squat": ("V04", "未选部位的杠铃后蹲"),
}
CASES.update(EXTRA)
MONTHS = {
    *EXTRA,
    "M06",
    "duplicate_compound",
    "load",
    "same_day_reversal",
    "third_target_counterexample",
    "pull_month",
}


def grouped(repo):
    svc = TrainingService(repo)
    with training_clock("2026-10-01T12:00:00+08:00"):
        for e in (PULLDOWN, ROW):
            equip, kind, *_ = EQUIPMENT[e]
            svc.create_equipment(equip, kind, equipment_id=equip)
    for day, first, second in ((16, 9, 11), (21, 10, 9), (25, 11, 7)):
        entry = {
            "day": f"2026-11-{day}",
            "sets": {
                PULLDOWN: [{"reps": first, "rir": 2}, {"reps": second, "rir": 2}],
                ROW: [{"reps": 10, "rir": 2}, {"reps": 8, "rir": 2}],
            },
        }
        history_session(svc, entry, BACK, "180s")


def single(repo, name):
    svc = TrainingService(repo)
    setup = condition(BENCH)
    exercise = BENCH
    goals = _selection(CHEST, 1)
    if name == "squat":
        exercise = "psa.ex.barbell_back_squat"
        setup["settings"] = {}
        goals = {}
    with training_clock("2026-10-01T12:00:00+08:00"):
        equip, kind, *_ = EQUIPMENT[BENCH]
        svc.create_equipment(equip, kind, equipment_id=equip)
        if name == "equipment":
            exercise = svc.create_exercise(
                "杠铃平板卧推（宽握，离心控制并在最低位置短暂停顿的长中文动作测试）",
                "repetitions",
                "barbell",
                "external_total_kg",
            )["exercise_id"]
            svc.create_equipment("第二台同型器械", kind, equipment_id="barbell-second")
    for day, n in ((25, 0),) if name == "zero_reps" else ((16, 8), (21, 10), (25, 9)):
        at = datetime.fromisoformat(f"2026-11-{day}T17:00:00+08:00")
        with training_clock(at) as c:
            session = svc.start_session("普通训练", started_at=at.isoformat())
            if name == "equipment" and day == 25:
                setup["equipment_instance_id"] = "barbell-second"
            ex = svc.add_exercise(session["id"], exercise, setup, goals, populate_sets=False)
            c[0] = at + timedelta(minutes=3, seconds=45)
            fields = dict(
                set_type="work",
                load_value=60,
                load_unit="kg",
                reps=n,
                started_at=(at + timedelta(minutes=3)).isoformat(),
                ended_at=c[0].isoformat(),
            )
            if n == 0:
                fields.update(completion_state="aborted", stop_reason="technical_limit")
            else:
                fields.update(
                    completion_state="completed", quality_status="acceptable", pain_flag=False
                )
                if name != "no_rir":
                    fields.update(rir=0 if name == "zero_rir" and day == 25 else 2)
            row = svc.add_set(ex["id"], fields)
            assert row["reps"] == n
            c[0] += timedelta(minutes=3)
            svc.end_session(session["id"], ended_at=c[0].isoformat())


def sign(db, name):
    clear()
    period = "month" if name in MONTHS else "week"
    options = dict(
        cutoff_time=MONTH_CUTOFF if period == "month" else END, timezone=ZONE, selection_context={}
    )
    if name == "same_day_reversal":
        month, cutoff, _ = month_seed(db, name)
        options["cutoff_time"] = cutoff
    with closing(Repository(db)) as repo:
        if name in EXTRA and name != "equipment":
            more(repo, name)
        elif name in ("pull_month", "pull_week"):
            grouped(repo)
        elif name in ("equipment", "squat", "zero_reps", "zero_rir", "no_rir"):
            single(repo, name)
        elif name == "ordinary":
            options, _ = seed_ordinary(repo)
        elif name in ("third_target_counterexample", "duplicate_compound"):
            options = _seed(repo, name)["analysis"]
        elif name != "same_day_reversal":
            options = seed_week(repo, "W05" if name == "M06" else name)
            if period == "month":
                options["cutoff_time"] = MONTH_CUTOFF
        with patch("healthzip.workflows.period_report.datetime", _clock(options["cutoff_time"])):
            report = create_report(
                repo,
                options,
                period=period,
                knowledge_root=Path(db).parent / "missing",
                **({"report_month": "2026-11"} if period == "month" else {}),
            )
        saved = load_report(repo, report["report_id"])
        assert saved["markdown"] == report["markdown"]
        return options, saved


if __name__ == "__main__":
    import traceback
    from contextlib import chdir
    from tempfile import TemporaryDirectory

    for case in CASES:
        with TemporaryDirectory() as f, chdir(f):
            try:
                options, report = sign(Path(f) / "repo.db", case)
                s = report["multi_period"]["observation_summary"]
                print(case, s["brief"]["finding"][:94], flush=True)
                for scope in (s.get("graph") or {}).get("scopes", []):
                    print(
                        "  ",
                        scope["label"],
                        scope["titles"],
                        [
                            (
                                r["name"],
                                r["position"],
                                r["load"],
                                len(r["refs"]),
                                list(r["breaks"].values()),
                                len(r["pairs"]),
                            )
                            for r in scope["rows"]
                        ],
                        flush=True,
                    )
                if case == "zero_reps":
                    print(
                        [
                            row
                            for row in report["markdown"].splitlines()
                            if "中止" in row or "0 次" in row
                        ][:5]
                    )
            except Exception:
                traceback.print_exc()
