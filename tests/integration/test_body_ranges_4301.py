"""Check the signed body paragraph against synthetic records and sleep revisions."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_highlight_scope_4292 import _write
from tests.muscle_judgment_fixture import BENCH, CHEST, MONTH_CUTOFF, training_clock
from tests.report_fixture_421 import issue
from tests.sleep_strength_fixture import import_sleep


@pytest.fixture
def sign(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def generate(reps, nights, *, loads=(), varying=False):
        with closing(Repository(tmp_path / "body.db")) as db:
            service = TrainingService(db)
            with training_clock("2026-10-01T12:00:00+08:00"):
                key = "sim-" + BENCH
                service.create_equipment(
                    key, service.get_exercise(BENCH)["equipment_type"], equipment_id=key
                )
            for i, (value, minutes) in enumerate(zip(reps, nights, strict=True)):
                start = datetime.fromisoformat("2026-11-03T18:00:00+08:00") + timedelta(days=4 * i)
                if minutes is not None:
                    import_sleep(db, start, minutes)
                with training_clock(start) as clock:
                    sid = service.start_session(
                        "合成",
                        started_at=start.isoformat(),
                        session_goals={"muscle_target_ids": [CHEST]},
                    )["id"]
                    rir = (3, 1)[i] if varying and i < 2 else 2
                    list(
                        _write(
                            service,
                            sid,
                            clock,
                            BENCH,
                            loads[i] if loads else 60,
                            [value] * 3,
                            rir=rir,
                            rest=360 if varying and i == 1 else 180,
                            primary=True,
                            limited=False,
                            shared=False,
                            targets=None,
                        )
                    )
                    service.end_session(sid, ended_at=(clock[0] + timedelta(minutes=1)).isoformat())
            report, summary = issue(db, MONTH_CUTOFF)
            rows = db.conn.execute("SELECT * FROM strength_set ORDER BY ended_at").fetchall()
            sleeps = db.conn.execute(
                "SELECT record_id FROM source_revision WHERE table_name='health_sample' "
                "ORDER BY revision_id"
            ).fetchall()
        assert len(rows) == 3 * len(reps)
        assert len(sleeps) == sum(n is not None for n in nights)
        text = summary["brief"]["body"]
        assert text in report["markdown"] and "不能" in text
        assert summary["graph"]["scopes"][0]["guide"]["sleep"] == text
        return text, summary, rows, sleeps

    return generate


@pytest.mark.parametrize(
    ("last", "direction"), [((7, 7), "持平"), ((8, 9), "回升"), ((6, 5), "回落")]
)
def test_unpaired_falls_are_not_the_latest_training_dates(sign, last, direction):
    text, summary, rows, _ = sign((10, 9, 8, 7, *last), (420, 390, None, 390, 400, 390))
    assert all(t in text for t in ("11/07→11/11", "11/11→11/15", "缺少", "回落", direction)), text
    assert "最近 2 次缺少" not in text
    assert "11/15→11/19" in text and "11/19→11/23" in text
    assert summary["body_review"]["sample"] == dict(
        sessions=6, nights=5, comparisons=3, position_pairs=9
    )
    expected = [(rows[i]["set_uuid"], rows[i + 3]["set_uuid"]) for i in (12, 9, 0)]
    assert [
        tuple(summary["evidence"][i]["refs"]) for i in summary["brief_links"]["body"]
    ] == expected


@pytest.mark.parametrize(("sleep", "varying"), [(410, True), (None, True), (None, False)])
def test_later_sleep_gap_cannot_erase_prior_pair_conditions(sign, sleep, varying):
    text, summary, rows, nights = sign((10, 9, 10, 11), (420, 390, sleep, 450), varying=varying)
    if varying:
        assert all(t in text for t in ("第 2、3 组实际休息", "180→360", "自报余力", "3→1")), text
        assert "第 1 组实际休息" not in text
    else:
        assert "180→360" not in text and "3→1 次" not in text
    if sleep is not None:
        assert summary["body_review"]["sample"]["comparisons"] == 3
        return
    if varying:
        assert "3→1 次" in text and "180→360 秒" in text
    assert "3→1→2" not in text and "180→360→180" not in text
    assert "11/03→11/07" in text and "11/11 缺少" in text and "只对上这两次" in text
    assert summary["body_review"]["sample"] == dict(
        sessions=4, nights=3, comparisons=1, position_pairs=3
    )
    links = [summary["evidence"][i] for i in summary["brief_links"]["body"]]
    assert len(links) == (3 if varying else 1)
    for slot, e in enumerate(links):
        originals = [rows[slot], rows[slot + 3]]
        assert e["refs"] == [r["set_uuid"] for r in originals]
        assert e["revisions"] == [r["revision"] for r in originals]
        assert e["body_refs"] == [[f"health_sample:{n['record_id']}"] for n in nights[:2]]
        assert e["body_values"] == [420, 390] and e["outcome_values"] == [10, 9]
        if varying:
            assert [r["rir"] for r in originals] == [3, 1]
            assert [r["rest_recorded_s"] for r in originals] == (
                [180, 360] if slot else [None, None]
            )


def test_monthly_denominator_is_separate_from_one_pair_after_returning_to_load(sign):
    text, summary, rows, _ = sign((10, 9, 8, 7), (420, 390, 410, 410), loads=(60, 60, 65, 60))
    assert text.index("3 场、3 晚") < text.index("11/03→11/07"), text
    assert all(
        t in text for t in ("本月", "11/15", "回到", "60 kg", "65 kg", "不能跨", "只对上这两次")
    )
    assert summary["body_review"]["sample"] == dict(
        sessions=4, nights=4, comparisons=1, position_pairs=3
    )
    (chosen,) = summary["brief_links"]["body"]
    assert summary["evidence"][chosen]["refs"] == [rows[i]["set_uuid"] for i in (0, 3)]


def test_conditions_do_not_acquire_unrelated_positions_across_a_second_pair(sign):
    text, summary, rows, _ = sign((10, 9, 8, 7, 6), (420, 390, None, 430, 415), varying=True)
    assert "3→1 次" in text and "180→360 秒" in text and "11/03 至 11/07" in text
    assert "3→1→2" not in text and "180→360→180" not in text
    assert summary["body_review"]["sample"] == dict(
        sessions=5, nights=4, comparisons=2, position_pairs=6
    )
    # There are two strict comparisons for each position. Only the primary
    # contributes both. The other positions changed only on the first pair.
    selected = [summary["evidence"][i]["refs"] for i in summary["brief_links"]["body"]]
    assert selected == [[rows[i]["set_uuid"], rows[i + 3]["set_uuid"]] for i in (9, 0, 1, 2)]


def test_body_condition_ranges_are_validated_before_publication(sign):
    from copy import deepcopy

    from healthzip.workflows.month_body_facts import validate_body

    _, summary, rows, _ = sign((10, 9, 10, 11), (420, 390, None, 450), varying=True)
    validate_body(summary)
    for mutation, code in [
        (dict(positions=[1, 3]), "source"),
        (dict(values=[180, 300]), "values"),
        (dict(method="planned"), "method"),
        (dict(members=[[rows[i]["set_uuid"] for i in pair] for pair in ((4, 7), (5, 8))]), "pairs"),
    ]:
        draft = deepcopy(summary)
        (claim,) = [c for c in draft["brief_claims"] if c["role"] == "body"]
        (condition,) = [g for g in claim["conditions"] if g["field"] == "rest_seconds"]
        condition.update(mutation)
        with pytest.raises(ValueError, match="body_observation_condition_" + code):
            validate_body(draft)


@pytest.mark.parametrize(("after_gap", "change"), [(7, "持平"), (8, "回升")])
def test_dated_post_gap_pair_remains_selectable_before_a_final_counterexample(sign, after_gap, change):
    text, summary, rows, _ = sign((10, 9, 8, 7, after_gap, 6), (420, 390, None, 390, 400, 410))
    assert "反例" in text and "11/15→11/19" in text and change in text
    linked = [summary["evidence"][i]["refs"] for i in summary["brief_links"]["body"]]
    assert linked == [[rows[i]["set_uuid"], rows[i + 3]["set_uuid"]] for i in (12, 9, 0)]
