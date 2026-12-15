"""Progress navigation uses completed sessions without editing the history."""

from contextlib import closing

from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService

BENCH = "psa.ex.barbell_bench_press"


def record(path, day, reps, *, stopped=False, load=60):
    with closing(Repository(path)) as repo:
        training = TrainingService(repo)
        at = f"2026-11-{day}T18"
        session = training.start_session("平板", started_at=f"{at}:00:00+08:00")
        item = training.add_exercise(
            session["id"],
            BENCH,
            {
                "side": "both",
                "load_basis": "external_total_kg",
                "load_basis_confirmed": True,
                "settings_confirmed": True,
                "rom_protocol": "full",
                "repetition_semantics": "simultaneous",
            },
        )
        training.add_set(
            item["id"],
            {
                "completion_state": "aborted" if stopped else "completed",
                "reps": reps,
                "load_value": str(load),
                "load_unit": "kg",
                "ended_at": f"{at}:04:00+08:00",
            },
        )
        training.end_session(session["id"], ended_at=f"{at}:08:00+08:00")
        return item["id"]


def progress(path):
    program = (
        "from healthzip.db.repository import Repository\n"
        "from healthzip.ui.sequence_review import render_exercise_progress\n"
        f"repo = Repository({str(path)!r})\n"
        "repo.conn.execute('PRAGMA query_only=ON')\n"
        f"render_exercise_progress(repo, {BENCH!r})\n"
        "repo.close()\n"
    )
    app = AppTest.from_string(program).run(timeout=30)
    assert not app.exception
    return app


def test_progress_keeps_manual_pair_then_returns_to_latest_without_ignoring_stop(tmp_path):
    path = tmp_path / "progress.sqlite"
    early, older, prior = (record(path, d, r) for d, r in [(21, 9), (25, 10), (26, 11)])
    app = progress(path)
    app.selectbox[0].set_value(older).run()
    assert [w.value for w in app.selectbox] == [older, early]
    recent = record(path, 28, 12, load=65)
    record(path, 30, 0, stopped=True, load=65)
    app.run()
    assert not app.exception
    assert [w.value for w in app.selectbox] == [older, early]
    reset = next(b for b in app.button if b.label == "返回最近完成记录")
    reset.click().run()
    assert not app.exception
    assert [w.value for w in app.selectbox] == [recent, prior]
    assert any("受限或中止" in w.value for w in app.warning)
    assert any("最近尝试" in w.value and "11-30" in w.value for w in app.markdown)
    assert any("最近完成" in w.value and "11-28" in w.value for w in app.markdown)
    assert any("负荷不同" in w.value for w in app.caption)
    assert not any("→" in w.value for w in app.markdown)
    app.run()
    assert [w.value for w in app.selectbox] == [recent, prior]


def test_same_time_completion_requires_explicit_choice_on_both_ends(tmp_path):
    path = tmp_path / "tie.sqlite"
    one = record(path, 25, 6)
    two = record(path, 25, 12)
    record(path, 27, 0, stopped=True)
    app = progress(path)
    assert app.selectbox[0].value is None
    assert len(set(app.selectbox[0].options)) == 2
    tied = [w.value for w in app.markdown if "最近完成（场次并列）" in w.value]
    assert len(tied) == 2 and all(any(reps in v for v in tied) for reps in ("6 次", "12 次"))
    app.selectbox[0].set_value(one).run()
    assert len(app.selectbox) == 1
    recent = record(path, 28, 8)
    app.run()
    app.selectbox[0].set_value(recent).run()
    assert not app.exception
    assert app.selectbox[1].value is None
    app.selectbox[1].set_value(two).run()
    assert [w.value for w in app.selectbox] == [recent, two]


def test_return_when_only_the_comparison_end_is_old(tmp_path):
    path = tmp_path / "previous.sqlite"
    old, prior, latest = (record(path, d, r) for d, r in [(21, 8), (25, 10), (26, 11)])
    app = progress(path)
    app.selectbox[1].set_value(old).run()
    app.run()
    assert [w.value for w in app.selectbox] == [latest, old]
    next(b for b in app.button if b.label == "返回最近完成记录").click().run()
    assert not app.exception
    assert [w.value for w in app.selectbox] == [latest, prior]
