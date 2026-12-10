import json
from contextlib import closing
from datetime import datetime

from healthzip.db.repository import Repository
from healthzip.workflows.coach_summary import (
    _observations,
    _sleep_counterexample,
    _sleep_group_fact,
    coach_summary_for_report,
    summary_markdown,
)
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import (
    audit_bundle,
    read_multi_period,
    read_muscle_judgment,
    reconstruct_report,
)
from tests.integration.test_muscle_judgment_issuance import _runtime
from tests.integration.test_muscle_judgment_issuance import seeded as seeded
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    PULLDOWN,
    ROW,
    ZONE,
    _session,
    seed_judgment_user,
)
from tests.muscle_judgment_model_fixture import controlled_response
from tests.sleep_strength_fixture import import_sleep


def test_offline_calendar_report_freezes_exact_j07_reading(tmp_path):
    def record(repo, final_sleep_minutes):
        seed_judgment_user(repo)
        for day, bench, incline in zip(("01", "08", "15", "22"), (11, 8, 7, 6), (10, 8, 7, 6), strict=True):
            _session(repo, f"2026-12-{day}", {BENCH: bench, INCLINE: incline, FLY: 12},
                     order=(BENCH, INCLINE, FLY), target=CHEST,
                     sleep_minutes=final_sleep_minutes if day == "22" else 450)

    def issue(repo):
        return create_report(repo, {"cutoff_time": "2026-12-31T23:59:59+08:00", "timezone": ZONE},
                             period="month", knowledge_root=tmp_path / "missing")

    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        record(repo, 450)
        report = issue(repo)
        snapshot = coach_summary_for_report(repo, report)
        identity = report["report_id"]
        assert snapshot == report["coach_summary"] == load_report(repo, identity, include_details=True)["coach_summary"]
        assert reconstruct_report(audit_bundle(repo, identity))["coach_summary"] == snapshot
        part, = snapshot["parts"]
        assert part["direction"] == "暂难判断" and not part["signed"]
        assert part["headline"] == "胸大肌整体暂难判断是进步、持平还是退步"
        assert snapshot["version"] == "coach-summary-4"
        assert "11→8→7→6 次" in part["facts"]
        assert "10→8→7→6 次" in part["facts"]
        assert "均为 12 次" in part["facts"]
        assert snapshot["sessions"] == 4
        assessment, = snapshot["body"]
        assert assessment["status"] == "no_link"
        assert "未找到与这次退步相符的身体线索" in assessment["statement"]
        assert "同期缺少可比的静息心率和 HRV 记录" in assessment["statement"]
        sleep, = snapshot["body_details"]
        assert sleep["night_count"] == 4
        assert "7.5 小时" in sleep["statement"] and "从 11 次降到 6 次" in sleep["statement"]
        assert "这几晚越睡越少" in sleep["statement"] and "睡眠质量和恢复状态仍待核对" in sleep["statement"]
        assert snapshot["primary_action"]["role"] == "fact_followup"
        brief = summary_markdown(snapshot, identity)
        assert "## 下次核对" in brief and "原组位 | 日期" not in brief and "## 下次先" not in brief
        assert "睡眠" not in brief and "身体状态按当天感受自行调整" in brief
        assert "查看身体记录与配对" in brief
        assert len(brief.encode()) < len(report["markdown"].encode())

        multi = read_multi_period(repo, report, fields=("strength", "periods", "sleep_strength_current"))
        entry = read_muscle_judgment(repo, report, CHEST)
        tracks = [row for row in _observations(multi, entry) if row["exercise_id"] == BENCH]
        paired = _sleep_counterexample(multi, tracks)
        assert paired["sleep_fact_id"] == sleep["sleep_fact_id"]
        groups = multi["sleep_strength_current"]["value"]["groups"]
        group = next(group for group in groups if group["fact_id"] == paired["sleep_fact_id"])
        row = group["rows"][0]
        relationship = {"series_id": group["series_id"], "pairs": [
            {"record_ref": row["record_refs"][0], "revision": row["revision"], "exposure_id": row["sleep_episode_id"]}
        ]}
        assert _sleep_group_fact(groups, relationship) == group["fact_id"]
        relationship["pairs"][0]["exposure_id"] = "different-night"
        assert _sleep_group_fact(groups, relationship) is None
        for key, mismatched in (("record_refs", ["different-original"]),
                                ("revision", row["revision"] + 1),
                                ("sleep_confirmation_known_before_training", False)):
            original = row.get(key)
            row[key] = mismatched
            assert _sleep_counterexample(multi, tracks) is None
            row[key] = original

    with closing(Repository(tmp_path / "sleep-only.sqlite3")) as repo:
        record(repo, 270)
        changed = issue(repo)["coach_summary"]
    assert changed["parts"] == snapshot["parts"]
    assert changed["primary_action"] == {key: val for key, val in snapshot["primary_action"].items()
                                         if key != "body_guidance"}
    new_sleep, = changed["body"]
    assert new_sleep["status"] == "cooccurs_with_decline"
    assert "较短睡眠和次数减少有时一起出现" in new_sleep["statement"]
    assert "睡眠时长相同但次数减少" in new_sleep["statement"]
    assert "较短睡眠后次数未减少" not in new_sleep["statement"]


def test_signed_month_changes_body_explanation_from_sleep_only(tmp_path, seeded):
    baseline, knowledge, _ = seeded
    days = [f"2026-12-{day:02d}" for day in (2, 9, 16, 23)]
    with closing(Repository(baseline)) as repo:
        for day, reps in zip(days, (11, 8, 10, 10), strict=True):
            _session(repo, day, {BENCH: reps}, order=(BENCH,), target=CHEST)
        for day, reps in zip((5, 12, 19, 26), (7, 8, 9, 10), strict=True):
            _session(repo, f"2026-12-{day:02d}", {PULLDOWN: reps, ROW: reps},
                     order=(PULLDOWN, ROW), target=BACK, representative=PULLDOWN)

    def sign(name, sleep_minutes):
        packets = {}

        def choose(_endpoint, _config, request, _timeout):
            packet = json.loads(request["messages"][1]["content"])
            target = packet["case"]["target"]
            packets[target] = packet
            return controlled_response(request, direction="improving" if target == "背阔肌" else "indeterminate")

        with closing(Repository(tmp_path / f"{name}.sqlite3")) as repo:
            with closing(Repository(baseline)) as source:
                source.conn.backup(repo.conn)
            for day, minutes in zip(days, sleep_minutes, strict=True):
                import_sleep(repo, datetime.fromisoformat(f"{day}T18:00:00+08:00"), minutes)
            report = create_report(repo, {"cutoff_time": "2026-12-31T23:59:59+08:00", "timezone": ZONE},
                                   period="month", knowledge_root=knowledge, judgment_request=_runtime(choose))
            entries = {target: read_muscle_judgment(repo, report, target) for target in (CHEST, BACK)}
            saved = load_report(repo, report["report_id"], include_details=True)["coach_summary"]
            assert saved == report["coach_summary"]
        return packets, entries, saved

    first_packets, first_entries, first = sign("equal-sleep", (450, 450, 450, 450))
    second_packets, second_entries, second = sign("shorter-sleep", (450, 360, 450, 360))
    assert first_packets.keys() == second_packets.keys() == {"胸大肌", "背阔肌"}
    for label, original in first_packets.items():
        revised = second_packets[label]
        assert original["sources"] == revised["sources"]
        for field in ("tracks", "action_options", "observation_options"):
            assert original["case"][field] == revised["case"][field]
    for target in (CHEST, BACK):
        original, revised = first_entries[target], second_entries[target]
        assert original["status"] == revised["status"] == "completed"
        assert original["input_record_refs"] == revised["input_record_refs"]
        assert original["audit"]["supplied_sources"] == revised["audit"]["supplied_sources"]
    assert first_entries[BACK]["target_assessment"]["direction"] == second_entries[BACK]["target_assessment"]["direction"] == "improving"
    assert first_entries[CHEST]["body_relationships"][0]["interpretation"] == "weakens_explanation"
    assert second_entries[CHEST]["body_relationships"][0]["interpretation"] == "cooccurrence_with_counterexamples"
    assert first["parts"] == second["parts"]
    primary = dict(first["primary_action"])
    assert primary.pop("body_guidance") == "身体状态按当天感受自行调整。"
    assert "body_preparation" not in primary
    assert primary == second["primary_action"]
    assert "未找到与这次退步相符的身体线索" in first["body"][0]["statement"]
    assert "这几晚越睡越少" in first["body_details"][0]["statement"]
    assert "sleep_fact_id" in first["body_details"][0]
    assert "较短睡眠后次数未减少" in second["body"][0]["statement"]
