"""Product-output requirements independent of the inferred observation target."""
import re
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.training.session_review_reading import _target_reading
from healthzip.ui.training_bridge import _session_body_reading
from tests.pretraining_fixture_419 import MULTI, ordinary_scenario, scenario, sign


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def signed(name):
        with closing(Repository(tmp_path / f"{name}.db")) as repo:
            return scenario(repo, name)["review"]

    return signed


def reading(review):
    today = review["today_reading"]
    return " ".join(today.get(part, "") for part in ("headline", "brief", "action", "followup", "body"))


@pytest.mark.parametrize(("name", "verb"), [("rise32", "多"), ("down32", "少")])
def test_recent_direction_before_coverage_and_name(run, name, verb):
    review = run(name)
    target, = review["target_performance"]["targets"]
    for exercises in (target["exercises"], list(reversed(target["exercises"]))):
        items = deepcopy(exercises)
        items[0]["exercise_name"] = "改名动作"
        revised = _target_reading({**target, "exercises": items}, "目标")
        text = revised["headline"] + revised["brief"]
        assert "分化" not in text
        assert f"{verb}做 2 次" in text and "连续" in text and "只有 2 次" in text
        assert revised["direction"] == target["direction"]
    assert "分化" not in reading(review)


def test_common_direction_is_not_common_magnitude(run):
    text = reading(run("different"))
    assert "分化" not in text and "都多做" not in text and "各多" not in text
    assert "8→9→12" in text and "10→11" in text


def test_truly_opposing_directions_and_limits(run):
    text = reading(run("opposing"))
    assert "分化" in text and "平板" in text and "上斜" in text and "夹胸" in text
    text = reading(run("stable_fall"))
    assert "持平" in text and "上斜" in text and "回落" in text
    assert "3 项动作都" not in text
    text = reading(run("partial"))
    assert "3 项中 2 项可比" in text and "夹胸" in text


def test_rebound_below_prior_peak_can_coexist_with_latest_agreement(run):
    text = reading(run("bounce"))
    assert "分化" not in text and "回升" in text and "高点" in text and "14→8→10" in text


def test_identical_sequences_are_explicitly_per_exercise(run):
    text = reading(run("same"))
    assert "各自" in text and "12→10→8" in text and "第 1 组" in text


@pytest.mark.parametrize("name", MULTI)
def test_no_new_actual_keeps_all_positions_and_distinct_question(run, name):
    expected = MULTI[name]
    for variant in (name + "-plain", name, name + "-unmarked"):
        review = run(variant)
        today = review["today_reading"]
        text = reading(review)
        for position, (old, latest) in enumerate(zip(*expected[-2:], strict=True), 1):
            assert re.search(rf"第 {position} (?:个工作)?组[^，。]*?{old}→{latest}", text), text
        assert "60 kg" in text and text.count("待观察") <= 1
        assert bool(today["source_question_ids"]) == (variant != name + "-plain")
        assert today.get("reason") and today.get("reassess")
        if name == "diverge":
            assert today["set_position"] == 2
            assert "休息" in today["action"] and "2" in today["action"] and "3" in today["action"]
        if name == "level":
            assert "常规" in today["action"] and "平台" not in text
        if name == "rise":
            assert "保持" in today["action"] and "进阶" in today["reassess"]
        if name == "dip":
            assert "重复" in today["action"] and "回到" in today["reassess"]


@pytest.mark.parametrize(("name", "required"), [
    ("only_first", ("8→10", "9→7", "8→6")), ("load", ("65 kg", "60 kg", "另")),
    ("recovered", ("8→12", "7→11", "6→10", "回升")), ("repeated", ("8→8", "7→7", "6→6", "偏低")),
    ("revised", ("订正", "9→5")), ("ineligible", ("暂不比较",)), ("backfill", ("补录",)),
    ("one", ("起点",)), ("first", ("起点",)), ("pain", ("相关不适",)), ("fatigue", ("明显疲劳",)),
    ("unknown", ("待确认",)), ("missing_state", ("核对疲劳",)),
])
def test_one_condition_at_a_time(run, name, required):
    signed = run(name)
    text = reading(signed)
    assert all(word in text for word in required), text
    if name in {"pain", "fatigue", "unknown"}:
        assert "按计划" not in signed["today_reading"]["action"]
    if name == "ineligible":
        assert "9→5" not in text
    if name == "only_first":
        assert text.count("8→10") == 1 and "12→10→8" not in text
    if name == "backfill":
        history = signed["today_reading"]["followup"]
        assert history.count("补录") == 1 and all(f"第 {i} 组 {v} 次" in history for i, v in enumerate((8, 7, 6), 1))
        assert "8→11" not in text and all(not o.get("followup")
            for entry in signed["muscle_judgments"] for o in entry["observation_actions"])


def test_actual_issue_clock_not_just_cutoff_controls_prior(run):
    signed = run("late_report")
    assert not signed["today_reading"]["source_question_ids"]
    assert all(not o.get("prior_observation")
               for entry in signed["muscle_judgments"] for o in entry["observation_actions"])


def test_week_month_deduplication_and_repeat_refresh(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "same.db")) as repo:
        data = scenario(repo, "both")
        initial = data["review"]["today_reading"]
        assert initial["source_question_ids"] == [data["reports"][-1]["report_id"]]
        # The same numeric pair also occurs earlier in the third set.
        assert initial["followup"].count("待观察") == 1
        for position, series in enumerate(("12→10→8", "11→9→7", "10→8→6"), 1):
            assert initial["followup"].count(f"第 {position} 组 {series} 次") == 1
            assert initial["followup"].count(f"第 {position} 组") == 1
        assert initial == sign(repo, data["session"], "2026-12-05T17:11:00+08:00", "refresh")["today_reading"]


def test_sleep_is_context_with_its_own_coverage_and_units(run):
    short = run("sleep225")
    baseline = short["body"]["review_baselines"]["main_sleep"]
    text = short["today_reading"].get("body", "")
    assert baseline["value"] == 225 and baseline["baseline_daily_n"] == 3
    assert all(s in text for s in ("07:00", "3 小时 45 分", "3 晚", "7 小时 30 分", "自评", "热身"))
    assert baseline["episode_complete"] is True and "完整" not in text
    for name in ("sleep480", "sleep_missing", "sleep_late", "sleep_other", "sleep_unknown"):
        other = run(name)["today_reading"]
        assert other["headline"] == short["today_reading"]["headline"]
        assert other["action"] == short["today_reading"]["action"]
        assert "恢复充分" not in other.get("body", "")
        if name == "sleep480":
            assert "8 小时" in other["body"]
        else:
            assert "7 小时 30 分" not in other.get("body", "")
            if name != "sleep_other":
                assert "3 小时 45 分" not in other.get("body", "")


def test_body_projection_keeps_raw_fields_without_printing_internal_units(run):
    cards = _session_body_reading(run("pain"))
    by_key = {card["metric_id"]: card for card in cards}
    for key in ("STATE-PAIN", "STATE-FATIGUE"):
        assert by_key[key]["unit"] in {"ordinal", "categorical"}
        assert by_key[key].get("display_unit", by_key[key]["unit"]) not in {"ordinal", "categorical"}


@pytest.mark.parametrize("variant", ["ordinary", "no_protocol", "warmup", "new_load"])
def test_ordinary_records_use_same_work_positions_without_certifying_a_protocol(tmp_path, monkeypatch, variant):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "ordinary.db")) as repo:
        data = ordinary_scenario(repo, variant)
        rows, review = data["records"], data["review"]
        text = reading(review)
        records = review["actions"][0]["recent_reading"]["records"]
        assert [r["position"] for r in records] == [1, 1, 1]
        assert {r["id"] for r in records} == {r["id"] for r in rows}
        assert [r["set_number"] for r in records] == ([1, 2, 2] if variant == "warmup" else [1, 1, 1])
        assert "12、10、8 次" in text and "60 kg" in text and "休息" in text
        assert "本场条件待核对" in text and "暂不可比" not in text
        assert ("未记录执行约定" if variant == "no_protocol" else "未记录休息约定") in text
        assert not review["today_reading"]["target_id"] and "胸大肌" not in text
        assert review["actions"][0]["recent_reading"]["recent_direction"] is None
        if variant == "new_load":
            assert review["today_reading"]["plan_check"] and "65 kg" in text


def test_repeated_refresh_cannot_resubmit_optional_explanation(tmp_path, monkeypatch):
    from healthzip.training import session_review
    from tests.integration.test_muscle_judgment_issuance import (
        _checked,
        _new_review,
        _runtime,
        seeded,
    )
    from tests.muscle_judgment_fixture import SESSION_CUTOFF, training_clock

    calls = []

    def controlled(_url, _settings, request, _timeout):
        calls.append(1)
        return _checked(request)

    args = seeded.__wrapped__(tmp_path, monkeypatch)
    runtime = _runtime(controlled)
    session, request = _new_review(args, monkeypatch, runtime)
    database, root, _ = args
    with closing(Repository(database)) as repo, training_clock(SESSION_CUTOFF):
        original, pending = session_review.issue_live_review(repo, request, judgment_request=runtime)
        assert pending and not calls
        extra = session_review.explain_live_review(repo, pending)
        assert extra and len(calls) == 1
        for i in (1, 2):
            clock = f"2026-12-02T17:0{i}:00+08:00"
            monkeypatch.setattr(session_review, "timestamp", lambda: clock)
            with training_clock(clock):
                again = session_review.capture_request(repo, session["id"], request_id=f"refresh-{i}",
                    knowledge_root=root, refresh=True, judgment_request=runtime)
                result, new_explanation = session_review.issue_live_review(repo, again, judgment_request=runtime)
                assert new_explanation is None and result["review"] == original["review"]
                assert session_review.live_explanation(result["review"], extra)
                assert len(calls) == 1

def test_missing_session_time_or_execution_measurement_cannot_confirm_an_order_or_change():
    from healthzip.workflows.observation_followup import execution_change, visible_before_session

    time = "2026-12-05T17:05:00+08:00"
    assert not visible_before_session({"_session_started_at": None}, time)
    assert not visible_before_session({"_session_started_at": time}, time)
    assert visible_before_session({"_session_started_at": "2026-12-05T17:06:00+08:00"}, time)
    action = {"followup_condition_changes": ["rest_seconds"], "followup": {"points": [{"rest_seconds": 140}]}}
    assert execution_change(action) == ("休息", "待确认")
    action["followup"]["from_ref"] = {"rest_seconds": 130}
    assert execution_change(action) == ("休息", "已变")


def test_identical_recent_values_do_not_hide_a_higher_prior_peak(run):
    target, = run("rise32")["target_performance"]["targets"]
    template = target["exercises"][0]["tracks"][0]
    # All latest triples match. One exercise has a fourth, older, higher value.
    for row in target["exercises"]:
        row["tracks"] = [deepcopy(template)]
    first = target["exercises"][0]["tracks"][0]
    first["points"].insert(0, {**first["points"][0], "date": "2026-11-14", "value": 14})
    first["qualified_segment"].update(pattern="fluctuating", max=14, records=4)
    text = _target_reading(target, "目标")["brief"]
    assert "未回到此前高点" in text and target["exercises"][0]["exercise_name"] in text
