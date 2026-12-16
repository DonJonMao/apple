"""Exercise progress follows a work slot, including cross-session times and stops."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_exercise_progress_425 import progress
from tests.integration.test_work_reading_424 import machines
from tests.muscle_judgment_fixture import BENCH, _condition, training_clock


def record(svc, day, rows, *, name="训练", side="both", machine=False):
    at = datetime.fromisoformat(f"2026-11-{day}T17:00:00+08:00")
    condition = dict(_condition(BENCH, machine), side=side)
    saved = []
    with training_clock(at) as t:
        session = svc.start_session(name, started_at=at.isoformat())
        instance = svc.add_exercise(session["id"], BENCH, condition)
        for minute, count, *load in rows:
            t[0] = at + timedelta(minutes=minute)
            saved.append(
                svc.add_set(
                    instance["id"],
                    dict(
                        set_type="work",
                        completion_state="aborted" if not count else "completed",
                        load_value=load[0] if load else 60,
                        load_unit="kg",
                        reps=count,
                        rir=2,
                        stop_reason="pain" if not count else None,
                        ended_at=t[0].isoformat(),
                    ),
                )
            )
        t[0] += timedelta(minutes=1)
        svc.end_session(session["id"])
    return saved


def seed_progress(svc, case, reverse=False):
    machines(svc.repo)
    if case in ("cross", "normal", "tied", "mixed"):
        first = {"cross": 6, "normal": 2, "tied": 4, "mixed": 6}[case]
        visits = [
            ("A", [(first, 12)] + ([(7, 9)] if case == "mixed" else [])),
            ("B", [(4, 6), (9, 7)]),
        ]
        if reverse:
            visits.reverse()
        return [r for name, rows in visits for r in record(svc, 25, rows, name=name)]
    done = record(svc, 23, [(4, 8), (7, 6)], name="A")
    done += record(svc, 25, [(4, 9), (7, 0)], name="B")
    done += record(svc, 26, [(4, 10)], name="C")
    rows = [(4, 11)]
    if case != "stopped":
        rows.append((7, 7, 55 if case == "lighter" else 60))
    done += record(
        svc,
        28,
        rows,
        name="D",
        machine=case == "machine",
        side="left" if case == "side" else "both",
    )
    return done


def rendered(app):
    return "\n".join(w.value for kind in (app.markdown, app.caption, app.warning) for w in kind)


@pytest.mark.parametrize("case", ["cross", "normal", "tied", "mixed"])
@pytest.mark.parametrize("reverse", [True, False])
def test_each_work_position_uses_its_own_time_in_both_input_orders(tmp_path, case, reverse):
    path = tmp_path / "synthetic.db"
    with closing(Repository(path)) as repo:
        points = seed_progress(TrainingService(repo), case, reverse)
    view = progress(path)
    text = rendered(view)
    originals = "\n".join(t.value for t in view.text)
    assert all(p["set_uuid"] in originals for p in points)
    if case == "tied":
        assert "先后不明" in text and "→" not in text
        assert "6 次" in text and "12 次" in text
    elif case == "normal":
        assert "12 → 6 次" in text and "6 → 12 次" not in text
    else:
        assert "6 → 12 次" in text and "12 → 6 次" not in text
        assert "11/25 17:04 至 11/25 17:06" in text
        if case == "mixed":
            assert "9 → 7 次" in text


@pytest.mark.parametrize("case", ["stopped", "resumed", "lighter", "machine", "side"])
def test_pending_second_work_set_survives_later_first_sets(tmp_path, case):
    path = tmp_path / "progress.db"
    with closing(Repository(path)) as repo:
        points = seed_progress(TrainingService(repo), case)
    source = next(p for p in points if p["completion_state"] == "aborted")
    view = progress(path)
    text = rendered(view)
    assert any(source["set_uuid"] in p.value for p in view.text)
    assert "11-25 17:07" in text and "0 次" in text and "中止" in text
    if case not in ("machine", "side"):
        assert "10 → 11 次" in text
    if case == "resumed":
        assert "第 2 组已有同条件新实绩" in text and "第 2 组仍待核对" not in text
    else:
        assert "第 2 组仍待核对" in text
        assert ("尚无该组位的新实绩" if case == "stopped" else "已有新实绩，但不可直接比较") in text
    view.selectbox[0].set_value(points[2]["session_exercise_id"]).run()
    assert not view.exception
    next(b for b in view.button if b.label == "返回最近完成记录").click().run()
    assert not view.exception and rendered(view) == text
