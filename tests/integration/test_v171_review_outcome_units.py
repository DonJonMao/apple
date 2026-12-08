"""Persisted work groups in the report and the whole-session review."""
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.semantics import TrainingError, timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from tests.integration.test_v171_phase2_performance import PROTOCOL, TARGET, selection
from tests.sleep_strength_fixture import import_sleep

CUTOFF = "2026-11-22T00:00:00+08:00"
ZONE = "Asia/Shanghai"
FIELDS = {"duration": "duration_s", "distance": "distance_m", "repetitions": "reps"}
NAMES = {"duration": "合成计时推举", "distance": "合成计距推举", "repetitions": "合成次数推举",
         "single": "合成单场计时", "missing_protocol": "合成缺协议计时"}
UNASSIGNED = "合成无目标计时"


def seed_units(workspace, *, extra_conditions=False, with_sleep=False, with_unassigned=False):
    database = workspace / ".local/healthzip.sqlite3"
    knowledge = workspace / ".local/knowledge"
    clock = [datetime.fromisoformat("2026-11-16T07:00:00+08:00")]

    def stamp(value=None):
        return timestamp(value) if value is not None else clock[0].isoformat()

    with (closing(Repository(database)) as repo, patch.object(training_service, "timestamp", stamp),
          patch.object(session_review, "timestamp", stamp)):
        service = TrainingService(repo)
        equipment = service.create_equipment("合成原器械", "barbell")
        other_equipment = service.create_equipment("合成另一器械", "barbell")
        condition = {"equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
                     "load_basis_confirmed": True, "rom_protocol": "declared_full", "side": "both",
                     "repetition_semantics": "simultaneous", "settings_confirmed": True,
                     "reference_protocol": PROTOCOL}
        goals = {"muscle_target_ids": [TARGET], "outcome_selection": selection("hypertrophy", 1)}
        if with_sleep:
            for day in (17, 20):
                import_sleep(repo, datetime.fromisoformat(f"2026-11-{day:02d}T07:00:00+08:00"), 450)
        modes = {**{mode: mode for mode in FIELDS}, "single": "duration", "missing_protocol": "duration"}
        names = dict(NAMES)
        if with_unassigned:
            names["unassigned"] = UNASSIGNED
            modes["unassigned"] = "duration"
        exercises = {key: service.create_exercise(name, modes[key], "barbell", "external_total_kg", side="bilateral")["exercise_id"]
                     for key, name in names.items()}
        refs = {key: [] for key in exercises}

        def work(day, values):
            clock[0] = datetime.fromisoformat(f"2026-11-{day:02d}T18:00:00+08:00")
            session = service.start_session("合成结局工作组", session_goals=goals)
            for key, readout, load, overrides in values:
                instance = service.add_exercise(session["id"], exercises[key], {**condition, **overrides})
                draft = service.add_set(instance["id"], {"completion_state": "draft", "reference_set": True})
                started = clock[0] + timedelta(minutes=1)
                clock[0] = started + timedelta(minutes=2)
                fields = {"completion_state": "completed", "load_value": load,
                    "load_unit": "kg", FIELDS[modes[key]]: readout, "rir": 2, "quality_status": "acceptable",
                    "started_at": started.isoformat(), "ended_at": stamp()}
                if readout is None:
                    with pytest.raises(TrainingError, match=f"完成组的 {FIELDS[modes[key]]} 必须大于0"):
                        service.edit_set(draft["set_uuid"], fields, base_revision=draft["revision"])
                    fields.update(completion_state="aborted", rir=None)
                actual = service.edit_set(draft["set_uuid"], fields, base_revision=draft["revision"])
                assert actual["condition"]["measurement_mode"] == modes[key]
                assert actual["id"] != actual["set_uuid"] and actual["revision"] > 1
                refs[key].append({"uuid": actual["set_uuid"], "id": actual["id"], "revision": actual["revision"],
                                  "session": session["id"], "date": started.date().isoformat(),
                                  "value": readout, "load": load})
            service.end_session(session["id"], ended_at=stamp())

        first_day = [("duration", 30, 60, {}), ("distance", 30, 60, {}), ("repetitions", 8, 60, {}),
                     ("single", 35, 60, {}), ("missing_protocol", 25, 60, {"reference_protocol": None})]
        second_day = [("duration", 45, 60, {}), ("distance", 45, 60, {}), ("repetitions", 10, 60, {})]
        if with_unassigned:
            first_day.append(("unassigned", 30, 60, {}))
            second_day.append(("unassigned", 45, 60, {}))
        work(17, first_day)
        work(18, [("missing_protocol", 40, 60, {"reference_protocol": None})])
        work(20, second_day)
        if extra_conditions:
            work(21, [("duration", 57, 65, {}),
                      ("duration", 55, 60, {"reference_protocol": {**PROTOCOL, "tempo": "slow"}}),
                      ("duration", 53, 60, {"equipment_instance_id": other_equipment["id"]}),
                      ("single", None, 60, {})])
        reports = {period: create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE}, period=period,
                                       knowledge_root=knowledge, include_details=True) for period in ("week", "month")}
        clock[0] = datetime.fromisoformat(CUTOFF) + timedelta(hours=10)
        session = service.start_session("合成结局整场回顾", session_goals=goals)
        for key, exercise in exercises.items():
            instance = service.add_exercise(session["id"], exercise, {**condition, **({"reference_protocol": None}
                                                                                    if key == "missing_protocol" else {})},
                                            targets={"muscle_target_ids": []} if key == "unassigned" else None)
            target = ("reps_min" if modes[key] == "repetitions" else FIELDS[modes[key]])
            service.add_set(instance["id"], planned={target: 8 if target == "reps_min" else 30})
        request = session_review.capture_request(repo, session["id"], request_id="synthetic-outcome-units",
                                                 knowledge_root=knowledge)
        issued = session_review.issue_review(repo, request)
        assert issued["status"] == "ready"
        return database, reports, issued["review"], refs, session["id"]


def observation_result(database, reports, review):
    with closing(Repository(database)) as repo:
        observed = {}
        for period, report in reports.items():
            rows = {}
            for key, name in NAMES.items():
                entries = trajectory_page(repo, report["report_id"], kind="strength", query=name)["items"]
                details = [trajectory_detail(repo, report["report_id"], entry["series_id"]) for entry in entries]
                rows[key] = [{"series_id": item["series"]["series_id"], "unit": item["series"].get("unit"),
                              "values": [p.get("value") for p in item["points"]],
                              "refs": [row["record_ref"] for row in item["items"]]} for item in details]
            observed[period] = rows
        return {"report_tracks": observed, "review_tracks": {a["exercise_name"]: a["comparison_trajectories"]
                                                               for a in review["actions"]}}


def test_periods_and_workbench_preserve_actual_measurement_kind(tmp_path):
    database, reports, review, refs, session = seed_units(tmp_path, extra_conditions=True, with_sleep=True)
    expected = {"duration": ("s", "秒", "时长（秒）", [30, 45]), "distance": ("m", "米", "距离（米）", [30, 45]),
                "repetitions": ("次", "次", "次数", [8, 10])}
    with closing(Repository(database)) as repo:
        blank = refs["single"][1]
        raw = TrainingService(repo).get_set(blank["uuid"])
        assert raw["completion_state"] == "aborted" and raw["duration_s"] is None and raw["revision"] == blank["revision"]
        for period, report in reports.items():
            multi = report["multi_period"]
            for key, (unit, label, column, values) in expected.items():
                source = refs[key][:2]
                name = NAMES[key]
                entries = trajectory_page(repo, report["report_id"], kind="strength", query=name)["items"]
                tracks = [trajectory_detail(repo, report["report_id"], entry["series_id"]) for entry in entries]
                track, = [item for item in tracks if [point["value"] for point in item["points"]] == values]
                assert track["series"]["unit"] == unit
                assert [row["record_ref"] for row in track["items"]] == [row["uuid"] for row in source]
                for observation in source:
                    link = trajectory_detail(repo, report["report_id"], track["series"]["series_id"], date=observation["date"],
                                             session_id=observation["session"], record_ref=observation["uuid"])
                    item, = link["items"]
                    assert item["row"][FIELDS[key]] == observation["value"] and item["row"]["load_value"] == "60"
                    assert item["row"]["id"] == observation["id"] and item["row"]["revision"] == observation["revision"]
                    if key != "repetitions":
                        assert item["row"]["reps"] is None
                assert f"| 实际负荷 | {column} |" in report["markdown"]
                if key != "repetitions":
                    assert f"30 → 45 {label}" in report["markdown"]
                    assert f"30 → 45 {label}。" in track["series"]["summary"]
            entry, = trajectory_page(repo, report["report_id"], kind="strength", query=NAMES["single"])["items"]
            one_measurement = trajectory_detail(repo, report["report_id"], entry["series_id"])
            assert [point["value"] for point in one_measurement["points"]] == [35]
            assert [item["record_ref"] for item in one_measurement["items"]] == [refs["single"][0]["uuid"]]
            actual_sleep_pairs = multi["sleep_strength"]["value"]["groups"]
            assert actual_sleep_pairs
            assert {ref for group in actual_sleep_pairs for row in group["rows"] for ref in row["record_refs"]} == {
                row["uuid"] for row in refs["repetitions"]}
            original = load_report(repo, report["report_id"], include_details=True)
            assert original["markdown"].encode() == report["markdown"].encode()

    actions = {row["exercise_name"]: row for row in review["actions"]}
    for key, (unit, _, _, values) in expected.items():
        action = actions[NAMES[key]]
        track, = [row for row in action["comparison_trajectories"] if row["direction"] == "higher"]
        assert (track["unit"], track["measurement_mode"], track["comparable_day_count"]) == (unit, key, 2)
        assert [point[FIELDS[key]] for point in track["points"]] == values
        assert [point["revision"] for point in track["points"]] == [row["revision"] for row in refs[key][:2]]
        if key != "repetitions":
            assert not action["clues"]
            assert all(option.get("reps") is None and option.get("load") is None
                       for group in action["groups"] for option in group["options"])
    for key, reason in (("single", "distinct_training_days_insufficient"),
                        ("missing_protocol", "review_training_protocol_incompatible")):
        only_track, = actions[NAMES[key]]["comparison_trajectories"]
        assert only_track["direction"] == "insufficient" and reason in only_track["comparison_limitations"]
        assert [point["value"] for point in only_track["points"]] == [row["value"] for row in refs[key] if row["value"] is not None]
    sorted_alternatives = sorted((track["points"][0]["value"], track["direction"]) for track in
                                 actions[NAMES["duration"]]["comparison_trajectories"] if track["direction"] != "higher")
    assert sorted_alternatives == [(53, "insufficient"), (55, "insufficient"), (57, "insufficient")]
    with closing(Repository(database)) as repo:
        assert session_review.load_review(repo, session, review["review_id"]) == review
