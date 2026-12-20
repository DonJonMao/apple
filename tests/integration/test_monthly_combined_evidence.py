"""Same synthetic training, independent exposure and timing changes, using public writers."""
from contextlib import closing
from datetime import datetime

import pytest

from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.workflows.period_report import create_report
from tests.integration.test_monthly_followup_handoff import _save_state
from tests.monthly_report_v3_fixture import BENCH, DAYS, TURN, import_sleep, seed_monthly_v3
from tests.synthetic_arrival import fixture_sql


def mixed_input(repo, scenario):
    fixture = seed_monthly_v3(repo, "M07")
    for i, day in enumerate(DAYS[2:]):
        with closing(Repository(repo.path)) as states:
            _save_state(states, day + "T16:30:00+08:00", fatigue=3 if i >= 4 else 1, muscle="chest")
        if scenario != "missing":
            import_sleep(repo, datetime.fromisoformat(day + "T18:00:00+08:00"),
                         [450, 450, 450, 450, 405, 375][i])
        rhr = (60, 60, 69, 60, 60, 60) if scenario == "opposed" else (60, 60, 60, 60, 68, 70)
        for kind, unit, value in (("RestingHeartRate", "count/min", rhr[i]),
                                  ("HeartRateVariabilitySDNN", "ms", 50 - i),
                                  ("BodyMass", "kg", 70 + i / 10)):
            pulse = kind == "RestingHeartRate"
            if pulse and scenario == "missing" and i >= 4:
                continue
            watch = "synthetic clock"
            if pulse and scenario == "changed" and i >= 4:
                watch += str(i)
            sample = {"id": kind + day, "type": "HKQuantityTypeIdentifier" + kind,
                      "value": value, "unit": unit, "start": day + "T08:00:00+08:00",
                      "end": day + "T08:00:00+08:00", "sourceName": watch,
                      "sourceVersion": "1", "device": "synthetic-watch"}
            if not (pulse and scenario == "no_protocol"):
                sample["protocol_id"] = kind + "-morning"
            revision = repo.one("SELECT max(revision_id) FROM source_revision")[0] or 0
            receipt = import_json_payload({"samples": [sample]}, repo, source_name="synthetic", source_kind="canonical")
            assert receipt.status == "completed" and receipt.new == 1
            # Simulate only the import arrival of the isolated inserted revision.
            at = "19:25" if pulse and scenario == "late" and i >= 4 else "08:04"
            fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE revision_id>?",
                              (f"{day}T{at}:00+08:00", revision))
            repo.conn.commit()
    return fixture["analysis"]


@pytest.mark.parametrize("scenario", ["aligned", "opposed", "missing", "changed", "no_protocol", "late"])
def test_distinct_signals_are_not_votes_for_recovery(tmp_path, scenario):
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        analysis = mixed_input(repo, scenario)
        result = create_report(repo, analysis, period="month", report_month="2026-11",
                               knowledge_root=tmp_path / "missing", include_details=True)
    summary = result["multi_period"]["observation_summary"]
    fact = next(f for f in result["muscle_judgments"][0]["descriptive_facts"] if f["exercise_id"] == BENCH)
    assert tuple(p["value"] for p in fact["points"] if p["phase"] == "in_period") == TURN
    assert summary["coverage"]["distinct_main_sleep_nights"] == (0 if scenario == "missing" else 6)
    streams = fact["body"]["physiology"]
    assert {i["metric"] for i in streams} == {"hrv_sdnn_ms", "resting_heart_rate_bpm", "STATE-FATIGUE"}
    assert not any(i["support"] for i in streams if i["metric"] != "resting_heart_rate_bpm")
    assert "SDNN" in "".join(summary["body"]) and "RMSSD" not in "".join(summary["body"])
    assert "不能拆成某块肌肉" in "".join(summary["body"])
    assert "主观疲劳" in "".join(summary["body"])
    supported = [p for s in streams for p in s["support"]]
    assert len(supported) == (2 if scenario == "aligned" else 0)
    if scenario == "late":
        assert "事后到达" in "".join(summary["body"])
    if scenario == "opposed":
        assert "不一致" in summary["brief"]["body"]
    if scenario == "aligned":
        assert all(word in summary["brief"]["body"] for word in ("睡眠", "静息心率", "不能"))
    if scenario in {"changed", "no_protocol", "late"}:
        assert summary["review_focus"] == "sleep"
    for point in fact["points"]:
        for item in point["physiology"]:
            baseline = item["personal_reference"]
            if baseline["days"]:
                assert baseline["date_range"][-1] < point["date"]


def test_duplicate_measurement_in_same_source_does_not_select_a_winner():
    from healthzip.analytics.muscle_judgment import _physiology
    from healthzip.analytics.report_observations import body_observations
    from tests.unit.test_report_observations import rows

    context = [{"id": str(i), "known_before_training": True, "metric": "resting_heart_rate_bpm",
                "value": v, "source_identity": ["clock", "morning"], "event_end": "2026-11-02T08:00:00+08:00"}
               for i, v in enumerate((60, 72))]
    points = rows([9, 8])
    for ordered in (context, context[::-1]):
        points[0]["physiology"] = _physiology({"physiology": [{**ordered[0], "value": 64, "id": "previous"}]}, {})
        observed = _physiology({"physiology": ordered}, {})
        assert {o["record_ref"] for o in observed} == {"0", "1"}
        points[1]["physiology"] = observed
        assert not body_observations(points)["physiology"][0]["pairs"]


def test_reserved_combination_order_change_aligned_signals_and_extra_source(tmp_path, monkeypatch):
    """Prespecified holdout. Execution before co-occurrence, separate night counts."""
    from tests.monthly_report_v3_fixture import CASES, INCLINE

    monkeypatch.setitem(CASES, "M07", {**CASES["M06"], "sleep": False})
    with closing(Repository(tmp_path / "holdout.db")) as repo:
        analysis = mixed_input(repo, "aligned")
        options = dict(period="month", report_month="2026-11", knowledge_root=tmp_path / "none", include_details=True)
        first = create_report(repo, analysis, **options)
        import_sleep(repo, datetime.fromisoformat(DAYS[-1] + "T18:00:00+08:00"), 375,
                     source="second device", namespace="second-exporter", device="another-watch")
        second = create_report(repo, analysis, **options)
    for report in (first, second):
        summary = report["multi_period"]["observation_summary"]
        assert summary["review_focus"] == "order" and "原顺序" in summary["brief"]["action"]
        assert "夹胸之后" in summary["brief"]["finding"]
        assert {a["exercise_id"] for a in summary["actions"]} == {INCLINE}
        assert summary["coverage"]["recorded_work_sets"] == 18
        assert summary["coverage"]["distinct_main_sleep_nights"] <= 6
        action, = summary["actions"]
        assert all(summary["evidence"][i]["series_id"] == action["series_id"] for i in action["body_evidence"])
        assert {summary["evidence"][i]["metric"] for i in action["body_evidence"]} >= {
            "resting_heart_rate_bpm", "hrv_sdnn_ms"}
    assert first["multi_period"]["observation_summary"]["coverage"]["distinct_main_sleep_nights"] == 6
    assert len(second["multi_period"]["raw_body_records"]) > len(first["multi_period"]["raw_body_records"])
