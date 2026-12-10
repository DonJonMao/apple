"""Complete original inputs must produce readable observations, not missing-data prose."""

import json
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.coach_body import _background_details, _body_inventory, _coverage_window
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.training.coach_complete_data_probe import generate, seed


@pytest.fixture(scope="module")
def complete_body_reports(tmp_path_factory):
    root = tmp_path_factory.mktemp("complete-body-readings")
    result = {}
    for name in ("all-body-usual", "multiple-body-worse"):
        folder, output = root / name, root / "reports"
        seed(folder, name)
        receipt = generate(folder, output, name, "body-regression")
        result[name] = {
            "folder": folder, "receipt": receipt,
            "brief": (output / f"{name}-brief.md").read_text(),
            "summary": json.loads((output / f"{name}-summary.json").read_text()),
            "facts": json.loads((output / f"{name}-body-facts.json").read_text()),
        }
    return result


def test_complete_normal_inputs_show_actual_normal_ranges_and_recorded_answers(complete_body_reports):
    case = complete_body_reports["all-body-usual"]
    summary, brief = case["summary"], case["brief"]
    assert summary["body_state"]["version"] == "coach-body-3"
    assert all(word in brief for word in ("主睡眠", "静息心率", "HRV（SDNN）", "HRV（RMSSD）", "个人平时范围内"))
    assert "练前疲劳自评4 次均为 1 级（0–4）" in brief
    assert "自评酸痛10 次均为 1 级（0–4）" in brief
    assert "疼痛自评10 次否认疼痛" in brief
    assert "体重 10 次同口径记录" in brief
    assert "睡眠时段内记录的 10 次血氧读数" in brief
    assert all(word not in brief for word in ("关系未确定", "原因仍未确定", "参照不足", "缺记录", "记录不全"))
    metrics = summary["body_state"]["metrics"]
    ratings = metrics["subjective_fatigue"]["paired_observations"]
    assert len(ratings) == 4 and {row["value"] for row in ratings} == {1}
    # Nine original work-group tracks share the same four original questionnaires.
    assert len({tuple(row["source_record_refs"]) for row in ratings}) == 4
    assert all(row["source_revisions"] for row in ratings)
    assert len(summary["track_facts"]) == 9


def test_complete_cochanges_expose_measured_background_without_causal_claim(complete_body_reports):
    case = complete_body_reports["multiple-body-worse"]
    summary, brief = case["summary"], case["brief"]
    assert "练前疲劳自评 1→2 级（0–4）" in brief
    assert "练前疲劳自评本期为 1→2→3→4 级（0–4）" in brief
    assert "练前主睡眠 8 小时→7 小时 30 分钟" in brief
    assert "静息心率 68 次/分，高于个人平时范围" in brief
    assert "HRV（SDNN） 35 ms，低于个人平时范围" in brief
    assert "自评酸痛10 次记录在 1–3 之间，首末为 1→3 级（0–4）" in brief
    assert "HRV（RMSSD） 10 个可评估日均在个人范围" in brief
    metrics = summary["body_state"]["metrics"]
    assert [row["value"] for row in metrics["subjective_fatigue"]["paired_observations"]] == [1, 2, 3, 4]
    primary = summary["body"][0]
    retained = {row["fact_id"] for row in summary["body_details"]}
    assert set(primary["related_fact_ids"]) <= retained
    assert all(fact["mechanism"] is None for fact in case["facts"]["body_observations"])
    # The full original evidence retains boundaries, refs, and limitations even
    # though the main brief no longer repeats them as an empty conclusion.
    deviations = case["facts"]["body_deviations"]["metrics"]["resting_heart_rate_bpm"]["evaluations"]
    assert any(row["reference_interval"] for row in deviations)
    assert all(word not in brief for word in ("50.1044", "67.8956", "关系未确定", "原因仍未确定"))


def test_unknown_questionnaire_scale_does_not_acquire_comparable_ordinal_reading(complete_body_reports):
    case = complete_body_reports["multiple-body-worse"]
    with closing(Repository(case["folder"] / "healthzip.sqlite3")) as repo:
        report = load_report(repo, case["receipt"]["report_id"])
        multi = read_multi_period(repo, report, fields=("periods", "window", "raw_subjective_records",
                                                       "raw_body_records", "training_longitudinal_profile"))
    original = deepcopy(multi)
    recorded = _body_inventory(multi, _coverage_window(multi), concise=True)
    native = _background_details(multi, recorded)
    assert native["soreness"] and native["pain"]
    for row in multi["raw_subjective_records"]:
        row["scale_version"] = "external_unanchored_scale"
    excluded = _background_details(multi, recorded)
    assert not excluded["soreness"] and not excluded["pain"]
    assert excluded["body_mass_kg"] == native["body_mass_kg"]
    assert excluded["oxygen_saturation_fraction"] == native["oxygen_saturation_fraction"]
    with closing(Repository(case["folder"] / "healthzip.sqlite3")) as repo:
        saved = load_report(repo, case["receipt"]["report_id"])
        assert saved["coach_summary"] == case["summary"]
        assert read_multi_period(repo, saved, fields=tuple(original))["raw_subjective_records"] == original["raw_subjective_records"]
