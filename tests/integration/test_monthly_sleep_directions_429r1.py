"""Directional descriptions of strictly paired sleep and one original work position."""

from collections import Counter
from contextlib import closing
from datetime import datetime
from itertools import product

import pytest

from artifacts.decision_425.periods import build as f
from healthzip.analytics.report_observations import body_observations
from tests.sleep_strength_fixture import import_sleep
from tests.unit.test_report_observations import rows


def test_nine_directions_partition_only_eligible_pairs_without_changing_counterexamples():
    # Exercise every sign combination once in one series, in non-monotone order.
    steps = list(product(("shorter", "same", "longer"), ("fall", "level", "rise")))
    reps, minutes = [11], [480]
    for sleep, performance in steps:
        minutes.append(minutes[-1] + {"shorter": -13, "same": 0, "longer": 13}[sleep])
        reps.append(reps[-1] + {"fall": -1, "level": 0, "rise": 1}[performance])
    points = rows(reps)
    for point, duration in zip(points, minutes, strict=True):
        point["sleep"] = [dict(minutes=duration, protocol=["watch", "A", "main", "v1"],
                               episode_id=point["date"], record_refs=[point["date"]])]
    sleep = body_observations(points[::-1])["sleep"]
    assert len(sleep["pairs"]) == 9 and not sleep["missing"]
    assert sleep["direction_counts"] == {f"{s}_{p}": 1 for s, p in steps}
    assert [p["sleep_outcome_direction"] for p in sleep["support"]] == ["shorter_fall"]
    assert {p["sleep_outcome_direction"] for p in sleep["counterexamples"]} == {
        "shorter_level", "shorter_rise", "same_fall", "longer_fall"
    }
    assert [(p["from_ref"], p["to_ref"]) for p in sleep["pairs"]] == [
        (a["id"], b["id"]) for a, b in zip(points, points[1:])
    ]
    points[4]["sleep"] = None
    points[7]["comparison_eligible"] = False
    incomplete = body_observations(points)["sleep"]
    assert len(incomplete["missing"]) == 4
    assert sum(incomplete["direction_counts"].values()) == len(incomplete["pairs"]) == 5
    assert not any({p["from_ref"], p["to_ref"]} & {points[i]["id"] for i in [4, 7]}
                   for p in incomplete["pairs"])


def _write(repo, reps, minutes, *, shared=False, arrival=None):
    training = []
    for day, n, duration in zip((2, 9, 16, 23), reps, minutes, strict=True):
        when = datetime.fromisoformat(f"2026-11-{day:02}T17:00:00+08:00")
        if duration is not None:
            import_sleep(repo, when, duration, available_at=arrival if day == 9 else None)
        actions = [(f.B, [n] * 3)]
        if shared:
            actions.append((f.F, [12] * 2))
        training.append(dict(day=day, hour=17, entries=actions, load=57))
    return f.make(repo, training)


def _verify_series(summary):
    for series in summary["body_review"]["series"]:
        entries = [summary["evidence"][i] for i in series["evidence"]]
        assert len(entries) == series["paired"] == sum(series["direction_counts"].values())
        assert Counter(e["sleep_outcome_direction"] for e in entries) == series["direction_counts"]
        for e in entries:
            assert all(e["body_refs"]) and all(e["body_revisions"])
            before, after = (summary["graph"]["marks"][uid] for uid in e["refs"])
            assert before["date"] < after["date"]
            assert before["set_position"] == after["set_position"] == series["position"]
            assert before["exercise_id"] == after["exercise_id"] == series["exercise_id"]


@pytest.mark.parametrize(("reps", "minutes", "counts", "phrases"), [
    ([6, 8, 9, 12], [389, 409, 445, 476], {"longer_rise": 3},
     ["3 次睡眠与次数都增加", "389→476", "6→12"]),
    ([9] * 4, [447] * 4, {"same_level": 3}, ["3 次睡眠与次数都持平", "447 分钟", "9 次"]),
    ([10, 8, 9, 12], [446, 421, 434, 470], {"shorter_fall": 1, "longer_rise": 2},
     ["睡眠缩短", "次数下降", "1 次共同", "2 次睡眠与次数都增加"]),
    ([10, 10, 11, 11], [435, 460, 460, 460], {"longer_level": 1, "same_rise": 1, "same_level": 1},
     ["睡眠延长", "次数持平", "睡眠持平", "次数增加", "1 次睡眠与次数都持平"]),
    ([10, 9, 8, 7], [470, 470, 411, 411], {"same_fall": 2, "shorter_fall": 1},
     ["1 次共同", "2 次反例", "睡眠持平", "次数下降"]),
    ([7, 8, 9, 11], [380, None, 460, 485], {"longer_rise": 1},
     ["1 次相邻", "1 次睡眠与次数都增加", "460→485", "9→11"]),
])
def test_signed_sleep_directions_link_the_exact_originals(tmp_path, monkeypatch, reps, minutes, counts, phrases):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "directions.sqlite3")) as repo:
        ids = _write(repo, reps, minutes)
        doc, summary = f.issue(repo, f.MONTH_CUTOFF)
        old = f.load_report(repo, doc["report_id"])
        assert old["markdown"] == doc["markdown"]
        assert f.read_multi_period(repo, old, fields=("observation_summary",))["observation_summary"] == summary
    body = summary["brief"]["body"]
    assert all(phrase in body for phrase in phrases), body
    assert "不能" in body and body in doc["markdown"]
    assert not any(x in body for x in ("0 次共同变化", "恢复正常", "导致", "加重"))
    scope, = summary["graph"]["scopes"]
    assert scope["guide"]["sleep"] == body
    assert set(summary["graph"]["marks"]) == set(ids)
    _verify_series(summary)
    assert all(row["direction_counts"] == counts for row in summary["body_review"]["series"])
    assert len(scope["body_pairs"]) == sum(counts.values())
    assert all(summary["graph"]["marks"][ref]["set_position"] == 1 for ref in scope["proofs"]["body"])
    assert {tuple(p["refs"]) for p in scope["body_pairs"]} == {
        tuple(summary["evidence"][i]["refs"]) for i in summary["brief_links"]["body"]
    }
    assert all("次数" in p["text"] for p in scope["body_pairs"])


def test_shared_nights_do_not_duplicate_the_primary_count_or_swap_exercises(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "shared.sqlite3")) as repo:
        _write(repo, [6, 7, 9, 11], [380, 405, 440, 468], shared=True)
        _, s = f.issue(repo, f.MONTH_CUTOFF)
    assert s["coverage"]["distinct_main_sleep_nights"] == len(s["graph"]["sleep"]) == 4
    assert "3 次睡眠与次数都增加" in s["brief"]["body"]
    assert "15 次" not in s["brief"]["body"]
    _verify_series(s)
    assert len(s["body_review"]["series"]) == 5
    for track in s["body_review"]["series"]:
        assert track["direction_counts"] == {"longer_rise" if track["exercise_id"] == f.B else "longer_level": 3}
    assert len(s["brief_links"]["body"]) == 3
    assert {s["graph"]["marks"][ref]["exercise_id"] for ref in s["graph"]["scopes"][0]["proofs"]["body"]} == {f.B}


@pytest.mark.parametrize("arrival,review", [("2026-11-28T20:10:00+08:00", 1), ("2026-12-04T07:10:00+08:00", 0)])
def test_late_middle_sleep_neither_creates_nor_bridges_a_pair(tmp_path, monkeypatch, arrival, review):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "late.sqlite3")) as repo:
        _write(repo, [7, 8, 9, 11], [381, 405, 440, 468], arrival=arrival)
        doc, s = f.issue(repo, f.MONTH_CUTOFF)
    _verify_series(s)
    assert s["body_review"]["retrospective_nights"] == review
    assert all(t["direction_counts"] == {"longer_rise": 1} for t in s["body_review"]["series"])
    selected = s["graph"]["scopes"][0]["proofs"]["body"]
    assert {s["graph"]["marks"][uid]["date"] for uid in selected} == {"2026-11-16", "2026-11-23"}
    assert (arrival in doc["markdown"]) is bool(review)
    assert "1 次睡眠与次数都增加" in s["brief"]["body"]


def test_two_flat_pairs_with_a_gap_do_not_imply_one_constant_sleep_duration(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "gap.sqlite3")) as repo:
        f.make(repo, [dict(day=d, hour=17, entries=[(f.B, [9])], sleep=duration)
                      for d, duration in zip((2, 8, 13, 18, 24), (389, 389, None, 468, 468), strict=True)])
        _, summary = f.issue(repo, f.MONTH_CUTOFF)
    text = summary["brief"]["body"]
    assert "2 次睡眠与次数都持平" in text
    assert "均为 468 分钟" not in text and "389→468" not in text, text
    assert "2 次" in text and "未能配对" in text
    series, = summary["body_review"]["series"]
    assert series["direction_counts"] == {"same_level": 2} and len(series["missing"]) == 2


def test_later_correction_changes_only_the_new_signed_direction(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "corrected.sqlite3")) as repo:
        ids = _write(repo, [7, 8, 9, 11], [381, 405, 440, 468])
        original, first = f.issue(repo, f.MONTH_CUTOFF)
        ref = ids[-3]
        revision = first["graph"]["marks"][ref]["revision"]
        with f.training_clock("2026-11-28T15:00:00+08:00"):
            f.TrainingService(repo).edit_set(ref, {"reps": 8}, base_revision=revision)
        fresh, second = f.issue(repo, f.MONTH_CUTOFF)
        old = f.load_report(repo, original["report_id"])
        assert old["markdown"] == original["markdown"] != fresh["markdown"]
        assert f.read_multi_period(repo, old, fields=("observation_summary",))["observation_summary"] == first
    assert second["graph"]["marks"][ref]["revision"] > revision
    earlier, = [t for t in first["body_review"]["series"] if t["position"] == 1]
    later, = [t for t in second["body_review"]["series"] if t["position"] == 1]
    assert earlier["direction_counts"] == {"longer_rise": 3}
    assert later["direction_counts"] == {"longer_rise": 2, "longer_fall": 1}
    assert later["counterexamples"] == 1 and earlier["counterexamples"] == 0
