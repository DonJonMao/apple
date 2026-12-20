"""Record-to-reading contracts for product repair, with real frozen reports."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import build_multi_period
from healthzip.workflows.period_report import _report_source_bindings, create_report, load_report
from healthzip.workflows.report_reading import focus_from_facts, rir_label, strength_findings
from tests.product_refresh_fixture import CONDITION, EXERCISE, make_trajectory
from tools.product_repair_report import make_clue

CUTOFF = {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"}


def test_three_positions_merge_as_one_action_but_keep_one_session_denominator(tmp_path):
    fields = make_trajectory(tmp_path / "same.sqlite3", [11, 10])
    with closing(Repository(tmp_path / "same.sqlite3")) as repo:
        multi = build_multi_period(repo, fields, period="week")
    assert len(strength_findings(multi["strength"])) == 1
    assert "3 个可比原组位" in multi["findings"][0]
    assert "RIR 2" in multi["findings"][0]
    grouped = multi["context"]["grouped_clues"]
    assert len(grouped) == 1 and grouped[0]["contrast_count"] == 1
    assert grouped[0]["lower_count"] == 1 and len(grouped[0]["positions"]) == 3
    assert len(grouped[0]["contrasts"][0]["current"]) == 3
    changed = deepcopy(multi["strength"])
    changed[-1]["comparison"]["difference"] = 1
    text = strength_findings(changed)[0]
    assert "分化" in text and "第 1 组比上期减少" in text and "第 3 组比上期增加" in text


def test_focus_uses_joint_fact_not_name_or_position_and_opens_frozen_sessions(tmp_path):
    path = tmp_path / "clue.sqlite3"
    fields = make_clue(path)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period="week", knowledge_root=tmp_path / "missing", include_details=True)
        multi = report["multi_period"]
        clue = multi["context"]["grouped_clues"][0]
        assert (clue["contrast_count"], clue["extra_prior_work_count"], clue["counterexample_count"]) == (3, 2, 1)
        assert "夹胸" in multi["focus"] and "另有 1 次" in multi["focus"]
        assert multi["focus_fact"]["fact_id"] == clue["fact_id"]
        # The readable sentence links through the frozen audit/focus object;
        # its internal identity is no longer printed in ordinary downloads.
        assert clue["fact_id"] not in report["markdown"]
        assert "本项对应上述实际记录" in report["markdown"]
        assert "2026-11-14、2026-11-28" in report["markdown"] and "2026-11-21" in report["markdown"]
        altered = deepcopy(multi)
        altered["strength"].reverse()
        for series in altered["strength"]:
            series["exercise"] = "Z改名动作"
        for item in altered["context"]["grouped_clues"]:
            item["exercise"] = "Z改名夹胸"
        unrelated = deepcopy(altered["strength"][0])
        unrelated.update(exercise="A无关动作", series_id="000000")
        altered["strength"].insert(0, unrelated)
        _, fact = focus_from_facts(altered["strength"], altered["body"], altered["context"])
        assert fact["fact_id"] == multi["focus_fact"]["fact_id"]
        assert fact["record_refs"] == multi["focus_fact"]["record_refs"]
    script = ("from healthzip.db.repository import Repository\n"
        "from healthzip.workflows.period_report import load_report\n"
        "from healthzip.ui.review_page import _render_readable_report\n"
        f"repo=Repository({str(path)!r})\n"
        f"report=load_report(repo,{report['report_id']!r})\n"
        "_render_readable_report(report,'synthetic-focus',repo=repo)\nrepo.close()")
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    app.button(key="open_focus_records:synthetic-focus").click().run(timeout=30)
    assert not app.exception
    assert len(app.selectbox(key="focus_session:synthetic-focus").options) == 4
    assert any("RIR 2" in item.value for item in app.markdown)


def test_real_saved_rir_zero_exact_bound_and_missing_survive_every_projection(tmp_path):
    path = tmp_path / "rir.sqlite3"
    with closing(Repository(path)) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        for day in (21, 28):
            at = datetime.fromisoformat(f"2026-11-{day}T17:00:00+08:00")
            with patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or (at + timedelta(hours=1)).isoformat())):
                session = service.start_session("合成RIR", started_at=at.isoformat())
                exercise = service.add_exercise(session["id"], EXERCISE, CONDITION)
                for i, (rir, qualifier) in enumerate(((0, "exact"), (2, "exact"), (4, "at_least"), (None, None))):
                    start = at + timedelta(minutes=i * 3)
                    saved = service.add_set(exercise["id"], {"completion_state": "completed", "set_type": "work", "load_value": 30,
                        "load_unit": "kg", "reps": 10 if day == 21 else 9, "rir": rir, "rir_qualifier": qualifier,
                        "started_at": start.isoformat(), "ended_at": (start + timedelta(seconds=30)).isoformat()})
                    assert rir_label(service.get_set(saved["set_uuid"])) == ("0", "2", "≥4", "未填")[i]
                service.end_session(session["id"], ended_at=(at + timedelta(minutes=30)).isoformat())
        report = create_report(repo, CUTOFF, period="week", knowledge_root=tmp_path / "missing", include_details=True)
        by_position = {s["position"]: s for s in report["multi_period"]["strength"]}
        for position, label in enumerate(("0", "2", "≥4", "未填"), 1):
            item = by_position[position]
            assert all(rir_label(point) == label for point in item["points"])
            assert item["rir_missing_n"] == (2 if position == 4 else 0)
            assert f"| {label} |" in report["markdown"]
        bounded_clue = next(clue for clue in report["multi_period"]["context"]["clues"] if clue["position"] == 3)
        assert bounded_clue["missing_rir_contrasts"] == 0
        assert bounded_clue["contrasts"][0]["rir_comparison"] == "bounded_cannot_compare_exactly"
        assert "无法精确比较" in report["markdown"]
        compact = load_report(repo, report["report_id"])
        assert rir_label(next(s for s in compact["multi_period"]["strength"] if s["position"] == 3)["points"][0]) == "≥4"
        before = report["markdown"]
        from tests.synthetic_arrival import remove_fixture_effects
        remove_fixture_effects(repo.conn)
        repo.conn.execute("DELETE FROM training_event")
        repo.conn.commit()
        assert load_report(repo, report["report_id"])["markdown"] == before


def test_citations_bind_specific_fact_and_unrelated_background_stays_complete():
    def item(identity, use=None):
        return {"claim_id": identity, "version": "1", "statement": identity, "citations": [{"title": identity}],
            "answer_bindings": [{"answer_complete": True, "target_coverage_complete": True,
                "target_claim": {"scope": {"use": use}}}] if use else []}
    rhr, strength, absent = item("FOLLOWUP-RHR-WEAR-COMPARABILITY"), item("MASTER-PROGRESSION-GOAL"), item("hrv", "within_window_missingness_not_absent_days")
    report = {"multi_period": {"strength": [{"series_id": "sets", "exercise": "卧推"}],
        "body": [{"series_id": "rhr", "metric": "resting_heart_rate_bpm"}]},
        "questions": [{"id": "W4", "evidence": {"items": [rhr, strength, absent]}}]}
    attached, help_items = _report_source_bindings(report)
    assert attached == {"rhr": [rhr], "sets": [strength]}
    assert help_items == [{"question_id": "W4", **absent}]
    assert report["questions"][0]["evidence"]["items"] == [rhr, strength, absent]


@pytest.mark.parametrize("metric,unit,raw,expected,label", [
    ("respiratory_rate_bpm", "count/min", 12, 12, "次/分"),
    ("resting_heart_rate_bpm", "count/min", 60, 60, "bpm"),
    ("oxygen_saturation_fraction", "fraction", 0.98, 98, "%"),
    ("sleep_stage", "min", 120, 2, "小时"),
])
def test_report_chart_converts_value_and_unit_together(metric, unit, raw, expected, label):
    import json
    series = {"series_id": "synthetic", "title": "合成记录", "metric": metric, "unit": unit,
        "points": [{"date": "2026-11-23", "value": raw}]}
    script = "from healthzip.ui.review_page import _render_multi_period_chart\n" + f"_render_multi_period_chart({{'body': [{series!r}]}}, 'units')\n"
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    chart = json.loads(app.get("plotly_chart")[0].proto.spec)
    assert chart["data"][0]["y"] == [expected]
    assert chart["layout"]["yaxis"]["title"]["text"] == label


def test_recent_single_fall_is_not_called_current_when_latest_calendar_period_empty(tmp_path):
    path = tmp_path / "empty-current.sqlite3"
    fields = make_trajectory(path, [13, 13, 13, 13, 12, 99], missing=(5,))
    with closing(Repository(path)) as repo:
        multi = build_multi_period(repo, fields, period="week", display_count=6)
    text = strength_findings(multi["strength"])[0]
    assert "本期首次" not in text
    assert "2026-11-22" in text and "首次少 1 次" in text
    assert "本期缺少可比记录" in text


def test_month_representative_and_latest_actual_effort_remain_separate(tmp_path):
    from tests.product_refresh_fixture import training_session
    path = tmp_path / "month-latest.sqlite3"
    fields = make_trajectory(path, [10, 11, 12, 13, 14, 15], period="month")
    with closing(Repository(path)) as repo:
        training_session(TrainingService(repo), datetime.fromisoformat("2026-11-26T17:00:00+08:00"), 3, rir=0, extra_sets=False)
        multi = build_multi_period(repo, fields, period="month")
    text = strength_findings(multi["strength"])[0]
    assert "本期场次代表值 15 次 / 4 场" in text
    assert "最近实际 2026-11-26 为 3 次、RIR 0" in text
    altered = deepcopy(multi["strength"])
    representative = next(series for series in altered if series["position"] == 1)
    representative["points"].append({**representative["points"][-1], "date": "2026-11-28", "occurred_at": "2026-11-28T18:00:00+08:00",
        "value": 999, "rir": 9, "comparison_eligible": False})
    changed = strength_findings(altered)[0]
    assert "最近实际 2026-11-26 为 3 次、RIR 0" in changed and "999" not in changed


def test_equal_joint_clues_choose_stable_record_identity_after_renaming_and_reordering(tmp_path):
    path = tmp_path / "two-clues.sqlite3"
    fields = make_clue(path)
    with closing(Repository(path)) as repo:
        multi = build_multi_period(repo, fields, period="week")
    first = deepcopy(multi["context"]["grouped_clues"][0])
    second = deepcopy(first)
    first.update(exercise="Z夹胸", series_ids=["stable-a"], fact_id="z-display-hash")
    second.update(exercise="A另一线索", series_ids=["stable-z"], fact_id="a-display-hash")
    for pair in second["contrasts"]:
        pair["previous"] = ["other-" + ref for ref in pair["previous"]]
        pair["current"] = ["other-" + ref for ref in pair["current"]]
    context = {"grouped_clues": [second, first]}
    _, original = focus_from_facts([], [], context)
    assert original["series_ids"] == ["stable-a"]
    first["exercise"], second["exercise"] = "A改名夹胸", "Z改名另一线索"
    context["grouped_clues"].reverse()
    _, renamed = focus_from_facts([], [], context)
    assert renamed["series_ids"] == original["series_ids"]
    assert renamed["fact_id"] == original["fact_id"] and renamed["record_refs"] == original["record_refs"]


def test_representative_original_pounds_are_not_joined_to_normalized_kilograms(tmp_path):
    path = tmp_path / "load-unit.sqlite3"
    fields = make_trajectory(path, [11, 10])
    with closing(Repository(path)) as repo:
        multi = build_multi_period(repo, fields, period="week")
    first = next(item for item in multi["strength"] if item["position"] == 1)
    first["points"][-1].update(recorded_load=66.14, recorded_unit="lb", load=30, unit="kg")
    text = strength_findings(multi["strength"])[0]
    assert "单边 66.14 lb" in text and "单边 30 lb" not in text


def test_quick_record_fallback_is_independent_of_generated_ids_and_input_order():
    def entry(series, exercise, at, pos=1):
        return dict(series_id=series, exercise_id=exercise, exercise=exercise, position=pos,
                    points=[dict(occurred_at=at, record_refs=[series], session_id=at)])

    later = "2026-11-10T13:10:00+08:00"
    first = "2026-11-10T05:01:00Z"
    other = entry("000", "fly", "2026-11-10T05:00:00Z", pos=2)
    for earlier_id, later_id in (("aaa", "zzz"), ("zzz", "aaa")):
        bench = entry(earlier_id, "press", first)
        squat = entry(later_id, "squat", later)
        for rows in ([bench, squat, other], [other, squat, bench]):
            text, fact = focus_from_facts(rows, [], {})
            assert "press" in text
            assert fact["record_refs"] == [earlier_id]
            assert fact["session_ids"] == [first]
