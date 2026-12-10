"""Replay body signals and report-specific, original-bound interpretations."""

import json
from contextlib import closing
from datetime import date, timedelta

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.ai.muscle_body_selection import body_packet, resolve_body_selection
from healthzip.analytics.body_deviations import build_body_deviations
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.db.repository import Repository
from healthzip.science.contracts import instant, validate_result
from healthzip.workflows.coach_body import body_background
from healthzip.workflows.coach_summary import summary_markdown
from healthzip.workflows.multi_period import build_multi_period
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.integration.test_v171_training_associations import (
    RHR,
    RMSSD,
    SDNN,
    SOURCE,
    SPO2,
    WEIGHT,
    insert,
    sample,
)
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    ZONE,
    _session,
    seed_judgment_user,
)

START = "2026-12-01T00:00:00+08:00"
CUTOFF = "2026-12-10T23:50:00+08:00"
STABLE = (58, 57, 59, 57, 58, 59, 58, 58, 57, 59, 58, 57, 59, 58, 58, 59, 57, 58, 59, 58)


def _at(day, clock="07:00:00"):
    return f"{day}T{clock}+08:00"


def _deviations(repo):
    return build_body_deviations(repo, window_start=START, window_end=CUTOFF, cutoff_time=CUTOFF,
                                 timezone_name=ZONE, source_filter=[SOURCE])


def _history(repo, metric=RHR, unit="bpm"):
    first = date(2026, 11, 10)
    rows = [sample(metric, f"reference-{metric}-{offset}", _at(first + timedelta(days=offset)),
                   number, unit) for offset, number in enumerate(STABLE)]
    insert(repo, rows, available="2026-11-09T00:00:00+08:00")
    return rows


def test_personal_deviation_uses_prior_visible_days_and_existing_revisions(tmp_path):
    with closing(Repository(tmp_path / "deviation.sqlite")) as repo:
        rows = _history(repo)
        insert(repo, [
            sample(RHR, "day-1", _at("2026-12-01"), 64, "bpm"),
            sample(RHR, "day-1-again", _at("2026-12-01", "07:09:00"), 66, "bpm"),
            sample(RHR, "day-2", _at("2026-12-02"), 66, "bpm"),
            sample(RHR, "device-change", _at("2026-12-03"), 79, "bpm", device="second device"),
            sample(RHR, "different-clock", _at("2026-12-04", "08:00:00"), 84, "bpm"),
            sample(RHR, "raw-artifact", _at("2026-12-04"), 300, "bpm", quality="artifact"),
            sample(SDNN, "one-only", _at("2026-12-05"), 40, "ms"),
            sample(RMSSD, "separate-estimator", _at("2026-12-05"), 35, "ms"),
        ], available="2026-11-30T23:00:00+08:00")
        insert(repo, [{**rows[-1], "value": 100}], available="2026-12-01T21:00:00+08:00")
        result = _deviations(repo)
    rhr = result["metrics"]["resting_heart_rate_bpm"]
    first, second, device, hour = rhr["evaluations"]
    assert first["value"] == 65 and second["value"] == 66
    assert first["reference_valid_days"] == 20 and second["reference_valid_days"] == 21
    assert first["reference_center"] == 58
    assert first["reference_interval"][1] == pytest.approx(62.4478)
    assert first["direction"] == second["direction"] == "higher"
    assert device["status"] == hour["status"] == "insufficient_reference"
    assert rhr["exclusions"] == {"quality_or_visibility_unverified": 1}
    assert result["metrics"]["hrv_sdnn_ms"]["evaluations"][0]["value"] == 40
    assert result["metrics"]["hrv_rmssd_ms"]["evaluations"][0]["value"] == 35
    for metric in result["metrics"].values():
        validate_result(metric["metric_result"])
    used_first = [result["daily_facts"][ref] for ref in first["reference_fact_ids"]]
    used_second = [result["daily_facts"][ref] for ref in second["reference_fact_ids"]]
    assert next(row for row in used_first if row["date"] == "2026-11-29")["value"] == 58
    assert next(row for row in used_second if row["date"] == "2026-11-29")["value"] == 100
    assert len(result["daily_facts"][first["daily_fact_id"]]["records"]) == 2
    signal, = result["signals"]
    assert signal["kind"] == "repeated" and signal["outlying_days"] == 2
    assert signal["date"] == "2026-12-02" and signal["current"]["difference_from_reference_center"] == 8
    assert signal["next_step"]


def test_stable_period_and_zero_spread_have_distinct_meanings(tmp_path):
    with closing(Repository(tmp_path / "reference.sqlite")) as repo:
        first = date(2026, 11, 10)
        samples = [sample(SDNN, f"constant-{offset}", _at(first + timedelta(days=offset)),
                          35, "ms") for offset in range(20)]
        insert(repo, samples + [sample(SDNN, "sdnn-high", _at("2026-12-04"), 51, "ms")],
               available="2026-11-09T00:00:00+08:00")
        _history(repo)
        insert(repo, [sample(RHR, "rhr-stable", _at("2026-12-04"), 58, "bpm")],
               available="2026-11-30T00:00:00+08:00")
        result = _deviations(repo)
    assert result["signals"] == []
    rhr = result["metrics"]["resting_heart_rate_bpm"]["evaluations"][0]
    sdnn = result["metrics"]["hrv_sdnn_ms"]["evaluations"][0]
    assert rhr["status"] == "within_range" and sdnn["status"] == "zero_robust_spread"
    assert sdnn["reference_interval"] is None and sdnn["reference_valid_days"] == 20


def test_report_pairs_j07_four_nights_without_tripling_and_validates_model_selection(tmp_path):
    with closing(Repository(tmp_path / "j07.sqlite")) as repo:
        seed_judgment_user(repo)
        for index, day in enumerate(("2026-12-01", "2026-12-08", "2026-12-15", "2026-12-22")):
            _session(repo, day, {BENCH: (11, 8, 7, 6)[index], INCLINE: (10, 8, 7, 6)[index], FLY: 12},
                     order=(BENCH, INCLINE, FLY), target=CHEST, sleep_minutes=450)
        cutoff = "2026-12-31T23:50:00+08:00"
        current = {"cutoff_time": cutoff, "timezone": ZONE, "selection_context": {}}
        multi = build_multi_period(repo, current, period="month", display_count=2,
                                   knowledge_root=tmp_path / "absent", with_judgment_history=True)
        case = next(row for row in prepare_report_judgments(multi) if row["target_id"] == CHEST)
    readings = case["body_relationships"]
    sleep = [row for row in readings if row["metric"] == "sleep_stage"]
    assert len(sleep) == 3 and {row["observation_count"] for row in sleep} == {4}
    bench = next(row for row in sleep if row["pairs"][0]["exercise_id"] == BENCH)
    assert bench["status"] == "counterexample"
    assert [row["outcome"] for row in bench["pairs"]] == [11, 8, 7, 6]
    assert all(row["revision"] and row["source_revisions"] for row in bench["pairs"])
    assert len({pair["exposure_id"] for pair in bench["pairs"]}) == 4
    assert "4 场训练对应 4 个不同夜晚" in bench["statement"]
    assert "7.5 小时" in bench["statement"] and "11 次降到 6 次" in bench["statement"]
    assert "这几晚越睡越少" in bench["statement"] and "睡眠质量和恢复状态仍待核对" in bench["statement"]
    missing = {row["metric"] for row in readings if row["status"] == "insufficient"}
    assert {"resting_heart_rate_bpm", "hrv_sdnn_ms"} <= missing
    wire, local_facts = body_packet(case, False)
    alias = next(alias for alias, row in local_facts.items() if row["fact_id"] == bench["fact_id"])
    assert all("record_ref" not in row for row in wire[alias]["pairs"])
    selection = resolve_body_selection([{"fact": alias, "interpretation": "weakens_explanation"}], local_facts)
    assert selection[0]["fact_id"] == bench["fact_id"]
    with pytest.raises(ValueError, match="invalid_body_relationship_interpretation"):
        resolve_body_selection([{"fact": alias, "interpretation": "cooccurrence"}], local_facts)


def test_body_signals_distinguish_stable_training_and_late_data(tmp_path):
    database = tmp_path / "late-observations.sqlite"
    knowledge = tmp_path / "absent"
    with closing(Repository(database)) as repo:
        seed_judgment_user(repo)
        _history(repo)
        for day, rhr, available in (("2026-12-01", 58, "08:00:00"),
                                    ("2026-12-02", 65, "08:00:00"),
                                    ("2026-12-03", 65, "08:00:00"),
                                    ("2026-12-04", 66, "20:00:00")):
            _session(repo, day, {BENCH: 10, INCLINE: 10, FLY: 12},
                     order=(BENCH, INCLINE, FLY), target=CHEST, sleep_minutes=450)
            insert(repo, [sample(RHR, f"rhr-{day}", _at(day), rhr, "bpm")], available=_at(day, available))
        date_later = "2026-12-08"
        insert(repo, [sample(RHR, "outside-separate-run", _at(date_later), 65, "bpm")], available=_at(date_later, "08:00:00"))
        current = {"cutoff_time": CUTOFF, "timezone": ZONE, "selection_context": {}}
        multi = build_multi_period(repo, current, period="month", display_count=2,
                                   knowledge_root=knowledge, with_judgment_history=True)
        case = next(row for row in prepare_report_judgments(multi) if row["target_id"] == CHEST)
        report = create_report(repo, current, period="month", display_count=2, knowledge_root=knowledge)
        identity = report["report_id"]
        summary = load_report(repo, identity)["coach_summary"]
        assert summary == report["coach_summary"]

    series = [row for row in case["body_relationships"] if row["metric"] == "resting_heart_rate_bpm"]
    current_signal, = [row for row in multi["body_deviations"]["signals"] if row["kind"] == "repeated"]
    assert current_signal["kind"] == "repeated" and current_signal["outlying_days"] == 3
    observed = next(row for row in series if row["status"] == "counterexample")
    assert observed["session_count"] == 3
    assert "实绩仍保持" in observed["statement"]
    assert len(observed["body_deviation_fact_ids"]) == 3
    assert {item["relation"] for item in observed["counterexamples"]} == {
        "personal_deviation_with_same_performance"
    }
    late = [row for row in series if row["status"] == "retrospective_only"]
    assert late and all(pair["timing"] == "late_record" and pair["source_revisions"][0]
                        for row in late for pair in row["pairs"])
    assert all(not row["supporting"] and not row["counterexamples"] for row in late)
    signal, = summary["body_signals"]
    part, = summary["parts"]
    assert part["direction"] == "暂难判断" and not part["signed"]
    bench, = [summary["track_facts"][track_id] for track_id in part["track_ids"]
              if summary["track_facts"][track_id]["exercise_id"] == BENCH]
    assert bench["values"] == [10, 10, 10, 10] and bench["pattern"] == "same"
    app = AppTest.from_string(f"""
from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.ui.phase4_report import render_frozen_workspace
from healthzip.workflows.period_report import load_report
with closing(Repository({str(database)!r})) as repo:
    render_frozen_workspace(repo, load_report(repo, {identity!r}), "positive-body")
""").run()
    assert not app.exception
    visible = [item.value for item in app.markdown]
    assert signal["statement"] in visible
    assert "静息心率" in signal["statement"] and "66 次/分" in signal["statement"]
    assert "高于个人平时范围" in signal["statement"]
    assert signal["fact_id"] == current_signal["fact_id"]
    assert current_signal["current"]["reference_valid_days"] == 23
    assert current_signal["current"]["value"] > current_signal["current"]["reference_interval"][1]
    assert "本期有 4 天偏离" in signal["statement"]
    assert part["headline"] in " ".join(visible) and summary["body_state"]["status"] == "not_applicable"
    coverage, = [row["statement"] for row in summary["body"] if row["status"] == "coverage"]
    assert "静息心率" in coverage and "时间对应不足" in coverage and "缺记录" not in coverage
    next(button for button in app.button if button.label == "查看身体记录与配对").click().run()
    assert not app.exception
    assert any("静息心率" in item.value and "66" in item.value for item in app.markdown)
    assert any(section.label == "核对指标来源与原始读数" for section in app.expander)
    originals = [record for item in app.json if isinstance(records := json.loads(item.value), list)
                 for record in records if isinstance(record, dict) and "recorded_value" in record and "record_ref" in record]
    assert [record["recorded_value"] for record in originals] == ["65", "65", "66", "65"]
    assert all(record["record_ref"].startswith("health_sample:") and record["revision"] for record in originals)


@pytest.mark.parametrize(("middle_rhr", "middle_reps", "arrival", "matched_to_decline", "complete_rhr"), [
    pytest.param(66, 8, "08:00:00", True, True, id="decline-with-timely-deviation"),
    pytest.param(66, 11, "08:00:00", False, True, id="stable-during-deviation"),
    pytest.param(66, 12, "08:00:00", False, True, id="improved-during-deviation"),
    pytest.param(66, 8, "20:00:00", False, True, id="deviation-recorded-after-training"),
    pytest.param(59, 8, "08:00:00", False, True, id="all-measured-rhr-in-personal-range"),
    pytest.param(59, 8, "08:00:00", False, False, id="sparse-current-rhr"),
])
def test_frozen_overview_separates_relevant_heart_rate_from_independent_signals(
        tmp_path, middle_rhr, middle_reps, arrival, matched_to_decline, complete_rhr):
    middle = "2026-12-02"
    database = tmp_path / "body-overview.sqlite"
    with closing(Repository(database)) as repo:
        seed_judgment_user(repo)
        _history(repo)
        if matched_to_decline:
            _history(repo, SDNN, "ms")
            date_without_work = "2026-12-08"
            insert(repo, [sample(RMSSD, "unpaired-rmssd", _at(date_without_work), 36, "ms")],
                   available=_at(date_without_work, "08:00:00"))
        for day, reps, rhr, known_at in (
            ("2026-12-01", 11, 58, "08:00:00"),
            (middle, middle_reps, middle_rhr, arrival),
            ("2026-12-03", 8, 58, "08:00:00"),
        ):
            _session(repo, day, {BENCH: reps}, order=(BENCH,), target=CHEST, sleep_minutes=450)
            if complete_rhr or day == middle:
                insert(repo, [sample(RHR, f"rhr-{day}", _at(day), rhr, "bpm")], available=_at(day, known_at))
            if matched_to_decline:
                insert(repo, [sample(SDNN, f"sdnn-{day}", _at(day), 58, "ms"),
                              sample(SPO2, f"spo2-{day}", _at(day), 98, "%"),
                              sample(WEIGHT, f"weight-{day}", _at(day), 67 + int(day[-2:]), "kg")],
                       available=_at(day, "08:00:00"))
        current = {"cutoff_time": CUTOFF, "timezone": ZONE, "selection_context": {}}
        report = create_report(repo, current, period="month", display_count=2, knowledge_root=tmp_path / "absent")
        saved = load_report(repo, report["report_id"])
        assert saved["coach_summary"] == report["coach_summary"]
        summary = saved["coach_summary"]
        entry = read_muscle_judgment(repo, saved, CHEST)
        if matched_to_decline:
            insert(repo, [sample(SDNN, f"sdnn-{middle}", _at(middle), 66, "ms")], available=_at(middle, "08:30:00"))
            combined = create_report(repo, current, period="month", display_count=2, knowledge_root=tmp_path / "absent")
            combined_summary = combined["coach_summary"]
            assert load_report(repo, report["report_id"])["coach_summary"] == summary
    observations = [row for row in entry["body_observations"] if row["metric"] == "resting_heart_rate_bpm"]
    middle_pairs = [pair for row in observations for pair in row["pairs"] if pair["date"] == middle]
    middle_pair, = middle_pairs
    assert middle_pair["revision"] and middle_pair["source_revisions"][0]
    assert (middle_pair["value"], middle_pair["outcome"]) == (middle_rhr, middle_reps)
    assert middle_pair["timing"] == ("before_training" if arrival == "08:00:00" else "late_record")

    reading = summary["body"][0]
    coverage = next(row for row in summary["body"] if row["status"] == "coverage")
    sleep_detail = next(detail for detail in [*summary["body"], *summary["body_details"]] if detail.get("metric") == "sleep")
    assert sleep_detail["sleep_fact_id"] and sleep_detail["night_count"] == 3
    brief = summary_markdown(summary, report["report_id"])
    rhr = summary["body_state"]["metrics"]["resting_heart_rate_bpm"]
    if matched_to_decline:
        assert reading["metric"] == "resting_heart_rate_bpm" and "静息心率" in reading["statement"]
        assert reading["status"] == rhr["status"] == "supported"
        chosen = next(row for row in observations if row["fact_id"] == reading["fact_id"])
        pairs = {pair["pair_id"]: pair for pair in chosen["pairs"]}
        comparison, = chosen["supporting"]
        before, after = (pairs[comparison[key]] for key in ("previous", "current"))
        assert (before["value"], before["outcome"], after["value"], after["outcome"]) == (58, 11, 66, 8)
        assert reading["pair_ids"] == [before["pair_id"], after["pair_id"]]
        assert "静息心率 58→66 次/分" in brief and "同组位 11→8 次" in brief
        assert "7 小时 30 分钟" not in brief and "7 小时 30 分钟" in sleep_detail["statement"]
        metrics = summary["body_state"]["metrics"]
        assert metrics["hrv_sdnn_ms"]["reference_days"] == {"within": 3, "outside": 0, "unassessed": 0}
        assert metrics["hrv_rmssd_ms"]["status"] == "unpairable" and metrics["hrv_rmssd_ms"]["record_count"] == 1
        assert metrics["oxygen_saturation_fraction"]["status"] == "recorded_unpaired"
        assert metrics["oxygen_saturation_fraction"]["record_count"] == metrics["body_mass_kg"]["record_count"] == 3
        mass, = metrics["body_mass_kg"]["background_facts"]
        assert mass["relationship_id"] == "body_mass_alongside_strength"
        assert mass["values"] == [68, 69, 70] and mass["observation_count"] == 3
        assert len(mass["originals"]) == 3 and all(record["revision"] for record in mass["originals"])
        assert "68–70" in mass["statement"] and "首末为 68→70 kg" in mass["statement"]
        assert "HRV（SDNN） 3 个可评估日均在个人范围" in coverage["statement"]
        assert "血氧饱和度已有记录，暂不能按相同测量口径比较" in coverage["statement"]
        combined_reading = combined_summary["body"][0]
        assert combined_reading["statement"].count("同组位 11→8 次") == 1
        assert "练前HRV（SDNN） 58→66 ms" in combined_reading["statement"]
        assert len(combined_reading["related_daily_fact_ids"]) == 1
        assert any(row["fact_id"] == combined_reading["related_fact_id"] for row in combined_summary["body_details"])
        assert not combined_summary["body_signals"]
        app = AppTest.from_string(f"""
from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.ui.phase4_report import render_frozen_workspace
from healthzip.workflows.period_report import load_report
with closing(Repository({str(database)!r})) as repo:
    render_frozen_workspace(repo, load_report(repo, {report['report_id']!r}), "heart-rate-pair")
""").run()
        assert not app.exception
        assert reading["statement"] in [item.value for item in app.markdown]
        next(button for button in app.button if button.label == "查看身体记录与配对").click().run()
        assert not app.exception
        assert any(expander.label == reading["statement"] for expander in app.expander)
        assert chosen["pairs"] in [json.loads(item.value) for item in app.json]
    else:
        assert sleep_detail["status"] == "counterexample" and sleep_detail["metric"] == "sleep"
        assert "7 小时 30 分钟" in sleep_detail["statement"] and "恢复程度仍未知" in sleep_detail["statement"]
        if middle_rhr == 66:
            assert rhr["reference_days"]["outside"] == 1 and "1 日超出个人范围" in coverage["statement"]
            assert rhr["status"] != "supported"
        elif complete_rhr:
            assert rhr["reference_status"] == "all_linked_values_within_range"
            assert reading["status"] == "comparable_no_match" and "静息心率" in reading["statement"]
            assert not summary["body_signals"]
        else:
            assert rhr["status"] == "unpairable" and "coverage" in rhr["reasons"]


def test_frozen_overview_does_not_treat_missing_body_data_as_normal(tmp_path):
    with closing(Repository(tmp_path / "no-body.sqlite")) as repo:
        seed_judgment_user(repo, through="2026-10-18")
        _session(repo, "2026-12-01", {BENCH: 11}, order=(BENCH,), target=CHEST)
        _session(repo, "2026-12-03", {BENCH: 8}, order=(BENCH,), target=CHEST)
        current = {"cutoff_time": CUTOFF, "timezone": ZONE, "selection_context": {}}
        report = create_report(repo, current, period="month", display_count=2, knowledge_root=tmp_path / "absent")
        reading, coverage = load_report(repo, report["report_id"])["coach_summary"]["body"]
    assert reading["status"] == "missing"
    assert "缺少" in reading["statement"] or "不足" in reading["statement"]
    assert coverage["status"] == "coverage" and "静息心率、HRV、疲劳自评缺记录" in coverage["statement"]


def test_sleep_shorter_and_lower_is_kept_with_reverse_observation(tmp_path):
    with closing(Repository(tmp_path / "short-sleep.sqlite")) as repo:
        seed_judgment_user(repo)
        for day, bench, sleep in (("2026-12-01", 11, 450), ("2026-12-03", 8, 360),
                                  ("2026-12-06", 10, 450), ("2026-12-08", 10, 360)):
            _session(repo, day, {BENCH: bench, INCLINE: 10, FLY: 12}, order=(BENCH, INCLINE, FLY),
                     target=CHEST, sleep_minutes=sleep)
        current = {"cutoff_time": CUTOFF, "timezone": ZONE, "selection_context": {}}
        multi = build_multi_period(repo, current, period="month", display_count=2,
                                   knowledge_root=tmp_path / "absent", with_judgment_history=True)
        case = next(row for row in prepare_report_judgments(multi) if row["target_id"] == CHEST)
    matched = next(row for row in case["body_relationships"] if row["metric"] == "sleep_stage"
                   and row["pairs"][0]["exercise_id"] == BENCH)
    assert matched["status"] == "mixed"
    assert {item["relation"] for item in matched["supporting"]} == {"shorter_sleep_and_lower_repetitions"}
    assert {item["relation"] for item in matched["counterexamples"]} == {"shorter_sleep_without_lower_repetitions"}
    assert "也有较短睡眠后次数未减少" in matched["statement"]


def test_multiple_indicators_keep_same_day_values_and_combine_hrv_family(tmp_path):
    with closing(Repository(tmp_path / "simultaneous.sqlite")) as repo:
        _history(repo)
        _history(repo, SDNN, "ms")
        _history(repo, RMSSD, "ms")
        insert(repo, [
            sample(RHR, "rhr-first", _at("2026-12-01"), 65, "bpm"),
            sample(RHR, "rhr-second", _at("2026-12-02"), 68, "bpm"),
            sample(SDNN, "sdnn-first", _at("2026-12-01"), 40, "ms"),
            sample(RMSSD, "rmssd-first", _at("2026-12-01"), 39, "ms"),
            sample(SDNN, "sdnn-second", _at("2026-12-02"), 58, "ms"),
            sample(RMSSD, "rmssd-second", _at("2026-12-02"), 58, "ms"),
        ], available="2026-11-30T23:00:00+08:00")
        result = _deviations(repo)
    concurrent, = [signal for signal in result["signals"] if signal["kind"] == "simultaneous"]
    assert concurrent["date"] == "2026-12-01" and set(concurrent["metric_families"]) == {
        "HRV", "resting_heart_rate_bpm"
    }
    by_metric = {item["metric"]: item["current"]["value"] for item in concurrent["members"]}
    assert by_metric == {"resting_heart_rate_bpm": 65, "hrv_sdnn_ms": 40}


@pytest.mark.parametrize(("fixture", "status", "reasons"), [
    pytest.param("missing", "missing", (), id="no-body-records"),
    pytest.param("late", "unpairable", ("timing",), id="after-training"),
    pytest.param("protocol", "unpairable", ("protocol",), id="incompatible-protocol"),
    pytest.param("sparse", "unpairable", ("coverage",), id="one-independent-reading"),
    pytest.param("steady-rhr", "comparable_no_match", (), id="paired-without-cooccurrence"),
    pytest.param("mixed-sleep", "supported_with_counterexample", (), id="sleep-change-and-counterexample"),
    pytest.param("equal-sleep", "counterexample", (), id="shared-four-equal-nights"),
])
def test_body_background_from_frozen_comparisons(tmp_path, fixture, status, reasons):
    dates = ("2026-12-02", "2026-12-04", "2026-12-07", "2026-12-09")
    bench = (11, 8, 10, 10) if fixture == "mixed-sleep" else (11, 8, 7, 6)
    sleeps = (450, 360, 450, 360) if fixture == "mixed-sleep" else (450,) * 4 if fixture == "equal-sleep" else (None,) * 4
    with closing(Repository(tmp_path / "frozen-body.sqlite")) as repo:
        seed_judgment_user(repo, through="2026-10-18")
        if fixture in {"late", "protocol", "sparse", "steady-rhr"}:
            _history(repo)
        for day, reps, incline, sleep in zip(dates, bench, (10, 8, 7, 6), sleeps, strict=True):
            _session(repo, day, {BENCH: reps, INCLINE: incline}, order=(BENCH, INCLINE), target=CHEST, sleep_minutes=sleep)
            if fixture in {"late", "protocol", "steady-rhr"} or (fixture == "sparse" and day == dates[0]):
                extra = {"device": None} if fixture == "protocol" else {}
                insert(repo, [sample(RHR, f"rhr-{day}", _at(day), 58, "bpm", **extra)],
                       available=_at(day, "20:00:00" if fixture == "late" else "08:00:00"))
        current = {"cutoff_time": CUTOFF, "timezone": ZONE}
        report = create_report(repo, current, period="month", display_count=2, knowledge_root=tmp_path / "absent")
        report = load_report(repo, report["report_id"], include_details=True)
        multi = report["multi_period"]
        facts = {row["fact_id"]: {**row, "target_id": CHEST} for row in
                 read_muscle_judgment(repo, report, CHEST)["body_observations"]}
    tracks = [{**series, "points": [point for point in series["points"] if
              instant(START) <= instant(point["occurred_at"]) < instant(CUTOFF)]}
              for series in multi["strength"] if series["exercise_id"] in {BENCH, INCLINE}]
    background = body_background(multi, tracks, facts, concise=False)
    state = background["body_state"]
    reading, = background["body"]
    assert state["status"] == reading["status"] == status
    assert state["window"]["timezone"] == ZONE and instant(state["window"]["end"]) == instant(CUTOFF)
    assert set(reasons) <= set(reading.get("reasons", ()))
    if fixture == "equal-sleep":
        assert "7.5 小时" in reading["statement"] and "越睡越少" in reading["statement"]
        assert "尚无法判断" in reading["statement"]
        assert reading["night_count"] == 4 and len(set(reading["pair_ids"])) == 4
        assert state["metrics"]["sleep_stage"]["observation_count"] == 4
        assert reading["sleep_fact_id"]
        changed = [{**track, "points": [{**point, "revision": point["revision"] + 1}
                    if point["date"] == dates[0] else point for point in track["points"]]} for track in tracks]
        reprojection = body_background(multi, changed, facts)
        assert reprojection["body_state"]["metrics"]["sleep_stage"]["observation_count"] == 3
        assert "4 个不同夜晚" not in reprojection["body"][0]["statement"]
    if fixture == "mixed-sleep":
        assert all(fragment in reading["statement"] for fragment in ("2026-12-04", "6 小时", "反例", "原因"))
        assert reading["counterexample_ref"]["pair_ids"] != reading["pair_ids"]
    if fixture == "steady-rhr":
        assert "4 场" in reading["statement"] and "尚无法判断" in reading["statement"]
    if fixture == "missing":
        assert not background["body_details"]
    current = body_background(multi, tracks, facts, concise=True)
    assert current["body_state"]["status"] == status
    coverage = next(row["statement"] for row in current["body"] if row["status"] == "coverage")
    expected = {"late": "时间对应不足", "protocol": "测量口径不合", "sparse": "练前配对不足",
                "steady-rhr": "可评估日均在个人范围"}
    if fixture in expected:
        assert expected[fixture] in coverage
    if fixture == "equal-sleep":
        assert "7 小时 30 分钟" in current["body"][0]["statement"]
