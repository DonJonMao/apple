import json
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta

import pytest

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.coach_summary import (
    _observations,
    _sleep_counterexample,
    _sleep_group_fact,
    body_navigation,
    build_coach_summary,
    coach_summary_for_report,
    part_interpretation,
    summary_markdown,
)
from healthzip.workflows.muscle_judgment import JudgmentRequest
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
    _items,
    _session,
    seed_judgment_user,
    training_clock,
)
from tests.muscle_judgment_knowledge_fixture import ENDPOINT
from tests.muscle_judgment_model_fixture import controlled_response
from tests.muscle_judgment_selection_fixture import controlled_selection_response
from tests.sleep_strength_fixture import import_sleep


def _bench_groups(repo, day, values, *, load=60, rir=2, alternate=False, custom_id=None):
    started = datetime.fromisoformat(f"{day}T18:00:00+08:00")
    service = TrainingService(repo)
    plan, = _items((BENCH,), CHEST, alternate=(BENCH,) if alternate else ())
    plan["targets"]["sets"] = [{"reps_min": 12, "reps_max": 12}] * len(values)
    with training_clock(started) as clock:
        goals = {} if custom_id else {"muscle_target_ids": [CHEST]}
        session = service.start_session("合成卧推", started_at=started.isoformat(), session_goals=goals)
        exercise = service.add_exercise(session["id"], custom_id or BENCH, plan["condition"],
                                        {} if custom_id else plan["targets"], populate_sets=False)
        for position, value in enumerate(values):
            began = started + timedelta(minutes=2 + position * 3)
            clock[0] = began - timedelta(seconds=30)
            original = service.add_set(exercise["id"], {"set_type": "work", "completion_state": "draft"})
            if value is None:
                continue
            clock[0] = began + timedelta(seconds=30)
            service.edit_set(original["set_uuid"], {"completion_state": "completed", "started_at": began.isoformat(),
                "ended_at": clock[0].isoformat(), "load_value": load, "load_unit": "kg", "reps": value, "rir": rir,
                "quality_status": "acceptable", "pain_flag": False}, base_revision=original["revision"])
        clock[0] = started + timedelta(minutes=3 + len(values) * 3)
        service.end_session(session["id"], ended_at=clock[0].isoformat())


def _j07_month(repo, tmp_path, *, judgment_request=None, day=10):
    return create_report(repo, {"cutoff_time": f"2026-12-{day:02}T23:55:00+08:00", "timezone": ZONE},
                         period="month", knowledge_root=tmp_path / "missing", judgment_request=judgment_request)


@pytest.mark.parametrize(("values", "pattern", "reading"), [
    ((13, 13, 13, 13, 13, 12), "last_drop", "前 5 场相同，末次减少 1 次"),
    ((11, 8, 10, 7), "mixed", "期间有升有降，末次低于首次"),
    ((12, 12, 12, 12), "same", "4 场均为 12 次"),
    ((8, 9, 10, 11), "continuous_up", "8→9→10→11 次"),
    ((11, 8), "two_down", "两次可比组位的记录中，末次减少 3 次"),
])
def test_month_distinguishes_actual_sequence_patterns(tmp_path, values, pattern, reading):
    with closing(Repository(tmp_path / "patterns.sqlite")) as repo:
        seed_judgment_user(repo, through="2026-10-18")
        for index, reps in enumerate(values, start=2):
            _bench_groups(repo, f"2026-12-{index:02}", (reps,), rir=2 if index % 2 == 0 else 3)
        report = _j07_month(repo, tmp_path)
    summary = report["coach_summary"]
    part, = summary["parts"]
    track, = summary["track_facts"].values()
    assert track["pattern"] == part["main_finding"]["pattern"] == pattern
    assert track["values"] == list(values) and track["session_count"] == len(values)
    assert track["comparison_status"] == "condition_changed"
    assert track["conditions"]["changed"] == ["rir"] and "rest_seconds" in track["conditions"]["unknown"]
    assert reading in summary_markdown(summary, report["report_id"])
    assert part["direction"] == "暂难判断" and not part["signed"]
    if pattern == "continuous_up":
        assert track["adjacent_changes"] == {"up": 3, "down": 0, "same": 0}
    if pattern == "last_drop":
        practice = summary["practice_reading"]
        assert practice["condition_to_check"] == "rir"
        assert "余力从 2 次变为 3 次" in practice["lines"][1]
        assert practice["condition_evidence"]["originals"] == [
            {"record_id": point["record_id"], "revision": point["revision"]} for point in track["points"][-2:]]


def test_month_keeps_work_group_boundaries_and_draft_out_of_actuals(tmp_path):
    with closing(Repository(tmp_path / "groups.sqlite")) as repo:
        seed_judgment_user(repo, through="2026-10-18")
        _bench_groups(repo, "2026-12-02", (11, 12, 8, 6, None), rir=None)
        early = _j07_month(repo, tmp_path, day=3)["coach_summary"]
        for day, first, third in ((4, 8, 9), (7, 7, 10), (9, 6, 11)):
            _bench_groups(repo, f"2026-12-{day:02}", (first, 12, third), rir=None)
        report = _j07_month(repo, tmp_path)

    assert early["parts"][0]["main_finding"]["pattern"] == "single_session"
    assert early["sessions"] == 1 and "4 个工作组" in early["parts"][0]["headline"]
    assert len(early["track_facts"]) == 4 and all(len(row["values"]) == 1 for row in early["track_facts"].values())
    summary = report["coach_summary"]
    positions = {row["position"]: row for row in summary["track_facts"].values()}
    assert {key: row["values"] for key, row in positions.items()} == {
        1: [11, 8, 7, 6], 2: [12, 12, 12, 12], 3: [8, 9, 10, 11], 4: [6]}
    part, = summary["parts"]
    assert set(part["key_track_ids"]) == {positions[pos]["id"] for pos in (1, 2, 3)}
    assert "原第 1 组" in part["headline"] and "逐次下降" in part["headline"]
    assert positions[1]["conditions"]["unknown"] == ["rir", "rest_seconds"]
    assert summary["body_state"]["status"] == "missing"


def test_month_does_not_merge_changed_load_or_equipment(tmp_path):
    with closing(Repository(tmp_path / "separate.sqlite")) as repo:
        seed_judgment_user(repo, through="2026-10-18", alternate_bench_after=0)
        _bench_groups(repo, "2026-12-02", (11,))
        _bench_groups(repo, "2026-12-04", (8,), load=62.5)
        _bench_groups(repo, "2026-12-07", (7,), alternate=True)
        _bench_groups(repo, "2026-12-09", (6,))
        report = _j07_month(repo, tmp_path)
    summary = report["coach_summary"]
    assert sorted(row["values"] for row in summary["track_facts"].values()) == [[7], [8], [11, 6]]
    assert summary["parts"][0]["main_finding"]["pattern"] == "two_down"
    assert "不同负荷、器械或动作设置" in summary["parts"][0]["scope"]


def test_month_uses_complete_records_beyond_model_track_and_point_budgets(tmp_path):
    from healthzip.analytics.muscle_judgment import MAX_POINTS, MAX_TRACKS, prepare_report_judgments
    from healthzip.workflows.multi_period import build_multi_period

    values = [23, 22, 21, 20, 19, 18, 19, 16, 15]
    with closing(Repository(tmp_path / "complete.sqlite")) as repo:
        seed_judgment_user(repo, through="2026-10-18")
        for index, reps in enumerate(values, start=1):
            _bench_groups(repo, f"2026-12-{index:02}", (reps, *([12] * (MAX_TRACKS - 1)), index + 7))
        current = {"cutoff_time": "2026-12-10T23:55:00+08:00", "timezone": ZONE}
        multi = build_multi_period(repo, current, period="month", display_count=2,
                                   knowledge_root=tmp_path / "missing", with_judgment_history=True)
        case = next(row for row in prepare_report_judgments(multi) if row["target_id"] == CHEST)
        report = _j07_month(repo, tmp_path)
        entry = read_muscle_judgment(repo, report, CHEST)
    summary = report["coach_summary"]
    actual = next(row for row in summary["track_facts"].values() if row["position"] == 1)
    opposite = next(row for row in summary["track_facts"].values() if row["position"] == MAX_TRACKS + 1)
    assert entry["coverage"]["candidate_tracks"] > MAX_TRACKS
    assert entry["coverage"]["presented_points"] <= MAX_POINTS < len(values) * (MAX_TRACKS + 1)
    sampled = [point for point in case["points"] if point["set_position"] == 1]
    assert sampled and all(before["value"] > after["value"] for before, after in zip(sampled, sampled[1:]))
    assert actual["points"][6]["record_id"] not in {point["id"] for point in sampled}
    assert all(point["set_position"] <= MAX_TRACKS for point in case["points"])
    assert len(summary["track_facts"]) == MAX_TRACKS + 1
    assert actual["values"] == values and actual["pattern"] == "mixed"
    assert actual["adjacent_changes"]["up"] == 1 and actual["id"] in summary["parts"][0]["key_track_ids"]
    assert opposite["pattern"] == "continuous_up" and opposite["id"] in summary["parts"][0]["key_track_ids"]
    assert "18→19→16" in summary_markdown(summary, report["report_id"])


def test_month_keeps_unmapped_actuals_and_freezes_attribution_and_deletions(tmp_path):
    shoulder = "muscle.deltoid"
    with closing(Repository(tmp_path / "corrected.sqlite")) as repo:
        seed_judgment_user(repo, through="2026-10-18")
        service = TrainingService(repo)
        with training_clock("2026-12-01T09:00:00+08:00"):
            custom = service.create_exercise("合成无映射动作", "repetitions", "barbell", "external_total_kg")["exercise_id"]
        _bench_groups(repo, "2026-12-02", (10,), custom_id=custom)
        moved = _session(repo, "2026-12-04", {BENCH: 11}, order=(BENCH,), target=CHEST)[BENCH]
        removed = _session(repo, "2026-12-07", {BENCH: 6}, order=(BENCH,), target=CHEST)[BENCH]
        earlier = _j07_month(repo, tmp_path)
        with training_clock("2026-12-11T09:00:00+08:00"):
            service.correct_set_target_attribution(moved["set_uuid"], CHEST, shoulder,
                                                   base_revision=moved["revision"], attribution_revision=0)
            service.delete_set(removed["set_uuid"], base_revision=removed["revision"])
        later = _j07_month(repo, tmp_path, day=12)
        replay = load_report(repo, earlier["report_id"])

    def originals(report):
        summary = report["coach_summary"]
        return {part["target_id"]: {point["record_id"] for key in part["track_ids"]
                 for point in summary["track_facts"][key]["points"]} for part in summary["parts"]}

    assert replay["coach_summary"] == earlier["coach_summary"] and replay["markdown"] == earlier["markdown"]
    assert originals(earlier)[CHEST] == {moved["set_uuid"], removed["set_uuid"]}
    assert originals(later)[shoulder] == {moved["set_uuid"]} and not originals(later)[CHEST]
    assert originals(earlier)[None] == originals(later)[None] and len(originals(later)[None]) == 1
    new_summary = later["coach_summary"]
    other = next(row for row in new_summary["parts"] if row["target_id"] is None)
    assert [new_summary["track_facts"][key]["exercise_id"] for key in other["track_ids"]] == [custom]
    assert "肌群归属待确认" in other["scope"]


def test_partial_month_uses_all_four_actual_sessions_and_both_pushes(tmp_path):
    dates = [f"2026-12-{day}" for day in ("02", "04", "07", "09")]
    with closing(Repository(tmp_path / "partial-month.sqlite")) as repo:
        seed_judgment_user(repo)
        originals = [_session(repo, day, {BENCH: bench, INCLINE: incline, FLY: 12},
                             order=(BENCH, INCLINE, FLY), target=CHEST, sleep_minutes=450)
                     for day, bench, incline in zip(dates, (11, 8, 7, 6), (10, 8, 7, 6), strict=True)]
        report = create_report(repo, {"cutoff_time": "2026-12-10T00:30:00+08:00", "timezone": ZONE},
                               period="month", knowledge_root=tmp_path / "missing")
        snapshot = load_report(repo, report["report_id"])["coach_summary"]

    assert snapshot["sessions"] == 4
    part, = snapshot["parts"]
    finding = part["main_finding"]
    assert part["direction"] == "暂难判断" and not part["signed"]
    assert finding["pattern"] == "continuous_down"
    assert set(finding["exercise_ids"]) == {BENCH, INCLINE}
    assert "完成次数连续下降" in finding["headline"]
    tracks = {snapshot["track_facts"][ref]["exercise_id"]: snapshot["track_facts"][ref] for ref in part["track_ids"]}
    for exercise, values in {BENCH: [11, 8, 7, 6], INCLINE: [10, 8, 7, 6], FLY: [12] * 4}.items():
        row = tracks[exercise]
        assert row["position"] == 1
        assert row["values"] == values
        assert [point["date"] for point in row["points"]] == dates
        assert [(point["record_id"], point["revision"]) for point in row["points"]] == [
            (session[exercise]["set_uuid"], session[exercise]["revision"]) for session in originals]
    assert "每只 20 kg" in tracks[INCLINE]["label"]
    focus = snapshot["next_observation"]
    assert focus["finding_id"] == finding["id"]
    assert {action["exercise_id"] for action in focus["actions"]} == {BENCH, INCLINE}
    practice = snapshot["practice_reading"]
    assert practice["condition_to_check"] == "rest_seconds"
    assert "杠铃平板卧推或上斜哑铃卧推" in practice["lines"][0] and "各是 6 次" in practice["lines"][0]
    assert "这组前歇了多久" in practice["lines"][1]
    assert "新重量下的次数另作比较" in practice["lines"][2]
    brief = summary_markdown(snapshot, report["report_id"])
    assert "截至 12 月 10 日" in brief and "根据已冻结报告整理" not in brief
    assert brief.index(finding["headline"]) < brief.index("胸大肌")


def test_month_finding_does_not_depend_on_model_primary_or_record_order(tmp_path, seeded):
    baseline, knowledge, _ = seeded
    with closing(Repository(baseline)) as repo:
        for day, bench, incline in zip((2, 4, 7, 9), (11, 8, 7, 6), (10, 8, 7, 6), strict=True):
            _session(repo, f"2026-12-{day:02}", {BENCH: bench, INCLINE: incline, FLY: 12},
                     order=(BENCH, INCLINE, FLY), target=CHEST)

    def issue(label, scope, primary_name=None):
        def choose(_, __, request, ___):
            case = json.loads(request["messages"][1]["content"])["case"]
            alias = next((ref for ref, name in case["exercises"].items() if name == primary_name), None)
            selection = controlled_selection_response(request, direction="declining", primary_exercise=alias)
            selection.update(synthesis="concordant" if scope == "task_class" else "limited_scope", judgment_scope=scope)
            return selection

        consent = NetworkConsent(True)
        client = MuscleJudgmentClient(AIConfig(ENDPOINT, "controlled", "synthetic", muscle_judgment_selection=True),
                                      transport=choose)
        runtime = JudgmentRequest(client, consent.grant()) if scope else None
        with closing(Repository(tmp_path / f"{label}.sqlite")) as repo:
            with closing(Repository(baseline)) as source:
                source.conn.backup(repo.conn)
            report = create_report(repo, {"cutoff_time": "2026-12-10T23:55:00+08:00", "timezone": ZONE},
                                   period="month", knowledge_root=knowledge, judgment_request=runtime)
            entry = read_muscle_judgment(repo, report, CHEST)
            multi = read_multi_period(repo, report)
        multi["strength"].reverse()
        entry["examined_actions"].reverse()
        for track in multi["strength"]:
            track["points"].reverse()
        reordered = build_coach_summary({**report, "muscle_judgments": [entry], "multi_period": multi})
        summary = report["coach_summary"]
        assert reordered["track_facts"] == summary["track_facts"]
        assert reordered["parts"][0]["main_finding"] == summary["parts"][0]["main_finding"]
        if entry["status"] == "completed":
            nonexportable = deepcopy(entry)
            for method in nonexportable["source_refs"].values():
                method["export_allowed"] = False
            restricted = build_coach_summary({**report, "muscle_judgments": [nonexportable], "multi_period": multi})
            part = restricted["parts"][0]
            scoped_reading = part["judgment"]["reading"]
            assert part["exportable"] is False and scoped_reading in part_interpretation(part)
            assert scoped_reading not in summary_markdown(restricted, None)
            assert restricted["track_facts"] == summary["track_facts"]
            assert restricted["next_observation"] == summary["next_observation"]
        return summary, entry

    results = [issue("offline", None), issue("bench", "single_action", "杠铃平板卧推"),
               issue("incline", "single_action", "上斜哑铃卧推"), issue("class", "task_class")]
    reference = results[0][0]
    for summary, entry in results:
        assert summary["track_facts"] == reference["track_facts"]
        assert summary["parts"][0]["main_finding"] == reference["parts"][0]["main_finding"]
        assert summary["next_observation"] == reference["next_observation"]
        assert summary["parts"][0]["direction"] == "暂难判断"
    assert results[0][1]["status"] == "unavailable"
    for (_, entry), exercise in zip(results[1:3], (BENCH, INCLINE), strict=True):
        assert entry["status"] == "completed", entry.get("reason_code")
        assert entry["target_assessment"]["scope"] == "single_action"
        assert entry["target_assessment"]["exercise_ids"] == [exercise]
    judgment = results[-1][0]["parts"][0]["judgment"]
    assert judgment["scope"] == "task_class" and judgment["scoped_direction"] == "declining"
    assert "胸部推举" in judgment["reading"]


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
        assert part["headline"] == "杠铃平板卧推和上斜哑铃卧推的完成次数连续下降。"
        assert snapshot["version"] == "coach-summary-7"
        assert snapshot["sessions"] == 4
        metrics = snapshot["body_state"]["metrics"]
        assert metrics["sleep_stage"]["status"] == "counterexample"
        assert metrics["resting_heart_rate_bpm"]["status"] == "missing"
        assert any(row["status"] == "coverage" for row in snapshot["body"])
        sleep = next(row for row in [*snapshot["body"], *snapshot["body_details"]] if row.get("metric") == "sleep")
        assert sleep["night_count"] == 4
        assert body_navigation(snapshot)["coach_sleep"] == sleep["sleep_fact_id"]
        assert snapshot["primary_action"] is None
        brief = summary_markdown(snapshot, identity)
        assert all(text in brief for text in ("11→8→7→6 次", "10→8→7→6 次", "4 场均为 12 次", "## 下次怎么练"))
        assert "下次计划有杠铃平板卧推或上斜哑铃卧推" in brief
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
    assert changed["track_facts"] == snapshot["track_facts"]
    assert changed["next_observation"] == snapshot["next_observation"]
    assert changed["body_state"]["status"] == "supported_with_counterexample"
    new_sleep = changed["body"][0]
    assert new_sleep["counterexample_ref"]["pair_ids"] and "4 小时 30 分钟" in new_sleep["statement"]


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
    assert first["track_facts"] == second["track_facts"]
    assert [row["main_finding"] for row in first["parts"]] == [row["main_finding"] for row in second["parts"]]
    assert first["primary_action"] == second["primary_action"]
    assert first["next_observation"] == second["next_observation"]
    assert first["body_state"]["status"] == "counterexample"
    assert any(row.get("sleep_fact_id") for row in [*first["body"], *first["body_details"]])
    assert second["body_state"]["status"] == "supported_with_counterexample"
    assert second["body"][0]["counterexample_ref"]["pair_ids"]
