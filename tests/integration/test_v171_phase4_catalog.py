import json
from contextlib import closing

import pytest

from healthzip.analytics.training_performance import build_performance_profiles
from healthzip.db.repository import Repository
from healthzip.science.contracts import Window
from healthzip.training.service import TrainingService
from healthzip.workflows import report_catalog, report_objects
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.multi_period import calendar_windows, strength_facts
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import (
    build_report_finding_links,
    report_finding_links,
    report_history_page,
    trajectory_detail,
    trajectory_page,
)
from healthzip.workflows.report_reading import strength_findings
from tests.integration.test_multi_period_boundaries import clock, revision
from tests.product_refresh_fixture import CONDITION, EXERCISE


def _insert(repo, identity, payload, markdown, *, user="local", created="2026-06-09T08:00:00+00:00"):
    repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
        (identity, user, created, json.dumps(payload, ensure_ascii=False), markdown))


def test_catalogue_pages_include_oldest_readable_body_and_keep_ties_unique(tmp_path):
    with closing(Repository(tmp_path / "synthetic-history.sqlite3")) as repo:
        for number in range(35):
            body = "早一期的完整正文含 Straße" if number == 0 else "冻结复盘的公开正文"
            _insert(repo, f"own-{number:02}", {"period": "week", "private_span": "内部片段"}, body)
        _insert(repo, "other-user", {"period": "week"}, "早一期的完整正文含 Straße", user="other")
        _insert(repo, "old-daily", {"period": "day", "report_date": "2026-06-01"}, "过去训练日日报",
                created="2026-06-01T07:00:00+00:00")
        repo.conn.commit()

        first = report_history_page(repo, period="week")
        last = report_history_page(repo, period="week", page=2)
        assert (first["total"], first["page_count"], len(first["items"]), len(last["items"])) == (35, 2, 30, 5)
        assert [r["report_id"] for r in first["items"] + last["items"]] == [f"own-{n:02}" for n in reversed(range(35))]
        matched = report_history_page(repo, period="week", page=2, query="STRASSE",
                                      date_from="2026-06-09", date_to="2026-06-09")
        assert matched["page"] == 1
        assert [r["report_id"] for r in matched["items"]] == ["own-00"]
        for query in ("内部片段", "根本不存在"):
            empty = report_history_page(repo, page=2, query=query)
            assert empty["total"] == 0 and empty["items"] == [] and empty["page"] == 1
        assert [r["report_id"] for r in report_history_page(repo, period="day", date_from="2026-06-01",
                date_to="2026-06-01")["items"]] == ["old-daily"]


def _synthetic_multi():
    strength, rows, parent_sets, goal_bindings = [], [], [], {}
    for index in range(1, 14):
        series_id, exercise = f"series-{index:02}", f"合成卧推{index:02}"
        days = ["2026-06-01", "2026-06-09"] if index == 13 else ["2026-06-01"]
        points = []
        for position, day in enumerate(days, 1):
            ref = f"group-{index:02}-{position}"
            # The same day also includes training independently for other exercises.
            session_id = index * 10 + position
            row = {"set_uuid": ref, "session_id": session_id, "reps": 5 + position,
                   "load_value": 62, "load_unit": "kg", "condition": {"reference_protocol": {"tempo": "4-0-1"}},
                   "revision": position}
            rows.append(row)
            points.append({"date": day, "occurred_at": day + "T11:00:00+08:00", "session_id": session_id,
                           "value": row["reps"], "reps": row["reps"], "record_refs": [ref], "comparison_eligible": True})
            if index == 13 and position == 2:
                parent_sets.append({"target_roles": {"muscle.pectoralis_major": "direct"},
                                    "source_record_ids": ["strength_set:" + ref]})
                goal_bindings[ref] = {"domain_id": "maximal_strength", "target_source": "user_explicit"}
        strength.append({"series_id": series_id, "title": exercise, "exercise": exercise,
                         "exercise_id": f"exercise-{index:02}", "summary": f"{exercise}按原组位保存。", "points": points})
    samples = [{"id": f"health_sample:{n:03}", "value": n + 50, "unit": "bpm",
                "event_end": ("2026-06-01" if n < 4 else "2026-06-02") + f"T08:{n%60:02}:00+08:00",
                "available_at": "2026-06-03T12:00:00+08:00", "device": "合成设备"} for n in range(101)]
    body = {"series_id": "body-01", "title": "合成静息心率", "summary": "观察同源合成心率。", "unit": "bpm",
            "points": [{"date": day, "value": chunk[-1]["value"], "observations": chunk,
                        "record_refs": [sample["id"] for sample in chunk]} for day, chunk in
                       [("2026-06-01", samples[:4]), ("2026-06-02", samples[4:])]]}
    return {"strength": strength, "body": [body], "raw_training_records": rows,
            "reading_strength_groups": [{"series_ids": [strength[-1]["series_id"]], "statement": "卧推末条原组"}],
            "training_longitudinal_profile": {"goal_bindings": goal_bindings,
                "muscle_exposure_parent_sets": parent_sets, "action_performance_profiles": [
                    {"source_record_ids": ["group-13-2"], "state": "progressing_signal"}]}}, samples


def test_catalogue_filters_full_frozen_trajectories_and_pages_all_originals(tmp_path, monkeypatch):
    with closing(Repository(tmp_path / "synthetic-trajectories.sqlite3")) as repo:
        multi, samples = _synthetic_multi()
        directory = report_objects._save_series_directory(repo, multi)
        _insert(repo, "local-id", {"period": "week", "multi_period_directory_ref": directory,
                                   "finding_links": build_report_finding_links(multi)}, "冻结正文")
        repo.conn.commit()

        reads = []
        original = report_objects.read_object

        def counted(repo, reference, **options):
            reads.append(repo.one("SELECT kind FROM report_content_object WHERE object_id=?", (reference["$frozen_object"],))[0])
            return original(repo, reference, **options)

        monkeypatch.setattr(report_objects, "read_object", counted)
        broad = trajectory_page(repo, "local-id", kind="strength", page_size=12)
        assert broad["total"] == 13 and len(broad["items"]) == 12
        last = trajectory_page(repo, "local-id", kind="strength", page=2, page_size=12)
        assert [r["series_id"] for r in last["items"]] == ["series-13"]
        filters = {"kind": "strength", "query": "卧推13", "exercise_id": "exercise-13",
                   "muscle_target": "muscle.pectoralis_major", "outcome_domain": "maximal_strength",
                   "performance_status": "progressing_signal", "evidence_status": "available"}
        found = trajectory_page(repo, "local-id", **filters, date_from="2026-06-09", date_to="2026-06-09")
        assert [r["series_id"] for r in found["items"]] == ["series-13"]
        assert not trajectory_page(repo, "local-id", **filters, date_to="2026-06-01")["items"]
        assert trajectory_page(repo, "local-id", exercise_id="exercise-01")["items"][0]["muscle_target_ids"] == []
        assert set(reads) == {"report-series-directory"}

        links = report_finding_links(repo, {"report_id": "local-id"})
        assert links[0] == {"statement": "卧推末条原组", "series_ids": ["series-13"],
                            "series_labels": {"series-13": "合成卧推13"}, "date": "2026-06-09",
                            "session_id": 132, "record_ref": "group-13-2"}
        row = trajectory_detail(repo, "local-id", "series-13", date="2026-06-09", session_id=132,
                                record_ref="group-13-2")["items"][0]
        assert row["row"]["reps"] == 7 and row["row"]["revision"] == 2
        with pytest.raises(ValueError, match="report_original_record_not_found"):
            trajectory_detail(repo, "local-id", "series-13", session_id=131, record_ref="group-13-2")

        chunks = [trajectory_detail(repo, "local-id", "body-01", page=p) for p in range(1, 4)]
        assert [len(c["items"]) for c in chunks] == [50, 50, 1]
        assert [r["row"]["id"] for c in chunks for r in c["items"]] == [sample["id"] for sample in samples]
        day = trajectory_detail(repo, "local-id", "body-01", date="2026-06-01")
        assert [r["row"]["value"] for r in day["items"]] == [50, 51, 52, 53]
        assert set(reads) == {"report-series-directory", "report-series-details"}


def test_catalogue_deep_links_are_report_members_and_user_owned(tmp_path):
    with closing(Repository(tmp_path / "synthetic-access.sqlite3")) as repo:
        multi, _ = _synthetic_multi()
        directory = report_objects._save_series_directory(repo, multi)
        _insert(repo, "other-user", {"period": "month", "multi_period_directory_ref": directory}, "另一个用户", user="other")
        _insert(repo, "old-inline", {"period": "day", "multi_period": {"strength": multi["strength"][:1]}}, "原文不变")
        repo.conn.commit()
        with pytest.raises(ValueError, match="joint_report_not_found"):
            trajectory_page(repo, "other-user")
        with pytest.raises(ValueError, match="frozen_report_content_missing"):
            trajectory_detail(repo, "other-user", "series-01", user_id="other")
        with pytest.raises(ValueError, match="report_trajectory_not_found"):
            trajectory_detail(repo, "old-inline", "series-13")
        historical = trajectory_detail(repo, "old-inline", "series-01", record_ref="group-01-1")
        assert historical["items"][0]["row"] is None
        assert historical["items"][0]["point"]["reps"] == 6
        assert "未保存" in historical["limitation"]
        assert repo.one("SELECT markdown FROM joint_period_report WHERE report_id='old-inline'")[0] == "原文不变"


def test_same_day_tempos_link_to_their_exact_frozen_sessions_and_groups(tmp_path):
    cutoff = "2026-06-06T00:00:00+08:00"
    with closing(Repository(tmp_path / "synthetic-protocol-trajectories.sqlite3")) as repo:
        service = TrainingService(repo)
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        cases = {}
        for hour, tempo, reps in [(10, "4-0-1", 7), (14, "2-0-1", 11)]:
            start = f"2026-06-01T{hour:02}:00:00+08:00"
            end = f"2026-06-01T{hour:02}:00:40+08:00"
            with clock(start):
                goals = {"outcome_selections": [{"domain_id": domain, "target_source": "user_explicit",
                    "effective_from": start, "priority": priority, "revision": 1} for domain, priority in (
                    ("maximal_strength", 1 if reps == 11 else 2), ("hypertrophy", 2 if reps == 11 else 1))]}
                session = service.start_session("合成训练", started_at=start, session_goals=goals)
                condition = {**CONDITION, "reference_protocol": {"protocol_id": "synthetic-bench", "version": "1",
                            "reference_policy_id": "first_work_set", "effort_protocol": "rir-2",
                            "rest_protocol": "user-180s", "tempo": tempo}}
                exercise = service.add_exercise(session["id"], EXERCISE, condition)
            with clock(end):
                row = service.add_set(exercise["id"], {"completion_state": "completed", "set_type": "work",
                    "load_value": 30, "load_unit": "kg", "reps": reps, "rir": 2,
                    "started_at": start, "ended_at": end})
                service.end_session(session["id"], ended_at=end)
            cases[tempo] = (session["id"], row["set_uuid"], reps)
        history = service.history_as_of(cutoff_time=cutoff)
        events = service.events_as_of(cutoff_time=cutoff)
        windows = calendar_windows(cutoff, "Asia/Shanghai", "week", display_count=2)
        base, _ = strength_facts(history, events, windows, cutoff)
        separated, _ = strength_facts(history, events, windows, cutoff, separate_protocols=True)
        assert len(base) == 1 and len(separated) == 2
        profile = build_performance_profiles(service, history, training_events=events, include_goal_index=True,
            window=Window(windows[0]["start"], cutoff, cutoff, "Asia/Shanghai"))
        assert {ref: goal["domain_id"] for ref, goal in profile["goal_bindings"].items()} == {
            cases["4-0-1"][1]: "hypertrophy", cases["2-0-1"][1]: "maximal_strength",
        }
        groups = [{"statement": strength_findings([series])[0], "series_ids": [series["series_id"]]} for series in separated]
        multi = {"strength": separated, "raw_training_records": history,
                 "reading_strength_groups": groups, "training_longitudinal_profile": profile}
        directory = report_objects._save_series_directory(repo, multi)
        _insert(repo, "separate-tempos", {"period": "week", "multi_period_directory_ref": directory,
                "finding_links": build_report_finding_links(multi)}, "两种节奏的冻结训练")
        repo.conn.commit()

        links = report_finding_links(repo, {"report_id": "separate-tempos"})
        by_goal = trajectory_page(repo, "separate-tempos", outcome_domain="hypertrophy")["items"]
        assert len(by_goal) == 1 and "4-0-1" in by_goal[0]["label"] and by_goal[0]["muscle_target_ids"] == []
        for link in links:
            series_id, = link["series_ids"]
            tempo = next(name for name in cases if name in link["statement"])
            session_id, ref, reps = cases[tempo]
            assert (link["date"], link["session_id"], link["record_ref"]) == ("2026-06-01", session_id, ref)
            detail = trajectory_detail(repo, "separate-tempos", series_id, date=link["date"],
                                       session_id=link["session_id"], record_ref=link["record_ref"])
            assert [item["row"]["reps"] for item in detail["items"]] == [reps]
            assert detail["series"]["protocol"]["tempo"] == tempo


@pytest.mark.parametrize("count", [23, 101])
def test_audit_r5_day_original_groups_are_owned_frozen_and_complete(tmp_path, count):
    date = "2026-06-01"
    cutoff = "2026-06-01T12:00:00+08:00"
    session_at = "2026-06-01T10:00:00+08:00"
    with closing(Repository(tmp_path / "synthetic-day-trajectories.sqlite3")) as repo:
        service = TrainingService(repo)
        with clock(session_at):
            service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
            warm_session = service.start_session("只有热身")
            warm = service.add_exercise(warm_session["id"], EXERCISE, CONDITION)
            warmup = service.add_set(warm["id"], {"completion_state": "completed", "set_type": "warmup",
                "load_value": 20, "load_unit": "kg", "reps": 5, "ended_at": session_at})
            service.end_session(warm_session["id"], ended_at=session_at)
            session = service.start_session("连续工作组")
            condition = {**CONDITION, "reference_protocol": {"tempo": "regular"}}
            action = service.add_exercise(session["id"], EXERCISE, condition)
            originals = [service.add_set(action["id"], {"completion_state": "completed", "set_type": "work",
                "load_value": 60, "load_unit": "kg", "reps": 8, "rir": 2, "ended_at": session_at}) for _ in range(count)]
            service.end_session(session["id"], ended_at=session_at)

        args = {"period": "day", "report_date": date, "knowledge_root": tmp_path / "no-knowledge"}
        selection = {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"}
        report = create_report(repo, selection, **args)
        report_id = report["report_id"]
        day = read_report_day(repo, report, date)
        refs = [row["set_uuid"] for row in originals]
        assert set(day["training"]["work_set_ids"]) == set(refs)
        assert day["training"]["warmup_set_count"] == 1
        assert trajectory_page(repo, report_id, query="不匹配的动作")["total"] == 0
        tracks = trajectory_page(repo, report_id, query="卧推")["items"]
        work_track, = [row for row in tracks if "连续工作组" in row["label"]]
        warm_track, = [row for row in tracks if "只有热身 · 热身" in row["label"]]
        work_id = work_track["series_id"]
        warm_item, = trajectory_detail(repo, report_id, warm_track["series_id"])["items"]
        assert warm_item["session_id"] == warm_session["id"] and warm_item["record_ref"] == warmup["set_uuid"]
        runs = repo.one("SELECT count(*) FROM analysis_run")[0]
        pages = [trajectory_detail(repo, report_id, work_id, page=page) for page in range(1, 2 if count == 23 else 4)]
        assert [len(page["items"]) for page in pages] == ([23] if count == 23 else [50, 50, 1])
        rows = [item for page in pages for item in page["items"]]
        assert [item["record_ref"] for item in rows] == refs
        assert [item["row"]["set_number"] for item in rows] == list(range(1, count + 1))
        assert all(item["session_id"] == session["id"] and item["row"]["rir"] == 2 for item in rows)
        assert pages[0]["series"]["protocol"]["tempo"] == "regular"
        first = originals[0]
        member = {"session_id": session["id"], "record_ref": first["set_uuid"]}
        before = trajectory_detail(repo, report_id, work_id, date=date, **member)
        assert before["items"][0]["row"]["revision"] == first["revision"]
        with pytest.raises(ValueError, match="joint_report_not_found"):
            trajectory_detail(repo, report_id, work_id, user_id="other", **member)
        with pytest.raises(ValueError, match="report_original_record_not_found"):
            trajectory_detail(repo, report_id, work_id, record_ref=warmup["set_uuid"])
        assert repo.one("SELECT count(*) FROM analysis_run")[0] == runs

        if count == 23:
            with clock("2026-06-01T13:00:00+08:00"):
                service.edit_set(first["set_uuid"], {"load_value": 62.5}, base_revision=first["revision"])
            corrected = create_report(repo, {**selection, "cutoff_time": "2026-06-01T14:00:00+08:00"}, **args)
            corrected_row = trajectory_detail(repo, corrected["report_id"], work_id, date=date, **member)["items"][0]["row"]
            assert corrected_row["load_value"] == "62.5" and corrected_row["revision"] > first["revision"]
            reopened = load_report(repo, report_id)
            assert reopened["markdown"].encode() == report["markdown"].encode()
            assert trajectory_detail(repo, reopened["report_id"], work_id, date=date, **member) == before
            _insert(repo, "summary-only-day", {"period": "day", "report_date": date}, "旧日报摘要")
            absent = trajectory_page(repo, "summary-only-day")
            assert absent["total"] == 0 and "未保存完整的原始明细" in absent["limitation"]
            with pytest.raises(ValueError, match="report_trajectory_not_found"):
                trajectory_detail(repo, "summary-only-day", work_id, **member)


def test_day_trajectory_outcomes_use_the_frozen_action_selection(tmp_path):
    day = "2026-11-05"
    at = f"{day}T18:00:00+08:00"
    goal = {"domain_id": "maximal_strength", "target_source": "user_explicit", "revision": "1", "effective_from": at}
    with closing(Repository(tmp_path / "synthetic-goal-trajectory.sqlite3")) as repo:
        service = TrainingService(repo)
        with clock(at):
            service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
            session = service.start_session("合成已指定", session_goals={"outcome_selection": goal})
            action = service.add_exercise(session["id"], EXERCISE, CONDITION)
            actual = {"completion_state": "completed", "load_value": 60, "load_unit": "kg", "reps": 8, "ended_at": at}
            specified = service.add_set(action["id"], actual)["set_uuid"]

        def freeze(cutoff):
            return create_report(repo, {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"}, period="day",
                                 report_date=day, knowledge_root=tmp_path / "no-knowledge")

        def only_group(report, domain):
            identity = report["report_id"]
            track, = trajectory_page(repo, identity, outcome_domain=domain)["items"]
            item, = trajectory_detail(repo, identity, track["series_id"])["items"]
            return item

        first = freeze(f"{day}T18:30:00+08:00")
        first_id = first["report_id"]
        scoped = trajectory_page(repo, first_id)
        assert scoped["facets"]["outcome_domains"] == {"maximal_strength": "最大力量"}
        assert trajectory_page(repo, first_id, outcome_domain="unspecified")["total"] == 0
        item = only_group(first, "maximal_strength")
        assert item["record_ref"] == specified
        frozen_goal = read_report_day(repo, first, day)["sessions"][0]["actions"][0]["goals"]
        assert item["point"]["goal"] == {**frozen_goal["outcome_selection"], "outcome_scope": "session"}
        assert all(item["point"]["goal"][field] == value for field, value in goal.items())

        with clock(f"{day}T19:00:00+08:00"):
            unassigned = service.start_session("合成未指定")
            unassigned_action = service.add_exercise(unassigned["id"], EXERCISE, CONDITION)
            unknown = service.add_set(unassigned_action["id"], {**actual, "ended_at": f"{day}T19:01:00+08:00"})["set_uuid"]
        mixed = freeze(f"{day}T19:30:00+08:00")
        assert only_group(mixed, "maximal_strength")["record_ref"] == specified
        assert only_group(mixed, "unspecified")["record_ref"] == unknown

        with clock(f"{day}T20:00:00+08:00"):
            replacement = service.replace_exercise(action["id"], EXERCISE, CONDITION,
                reason="合成目标变更", targets={"outcome_selection": {**goal, "domain_id": "hypertrophy", "revision": "2"}},
                base_revision=service.get_session_exercise(action["id"])["revision"])
            changed = service.add_set(replacement["id"], {**actual, "ended_at": f"{day}T20:01:00+08:00"})["set_uuid"]
        updated = freeze(f"{day}T20:30:00+08:00")
        assert only_group(updated, "hypertrophy")["record_ref"] == changed
        reopened = load_report(repo, first_id)
        assert only_group(reopened, "maximal_strength") == item
        assert trajectory_page(repo, first_id, outcome_domain="hypertrophy")["total"] == 0


@pytest.mark.parametrize("legacy_directory", [False, True], ids=["new", "frozen-v2"])
def test_body_only_day_trajectory_reads_the_frozen_record_and_revision(tmp_path, monkeypatch, legacy_directory):
    day = "2026-11-06"
    at = f"{day}T08:00:00+08:00"
    with closing(Repository(tmp_path / "synthetic-body-trajectory.sqlite3")) as repo:
        revision(repo, 58, "resting_heart_rate_bpm", 58, at, source="合成静息心率来源")
        repo.conn.commit()

        def freeze(date, cutoff):
            return create_report(repo, {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"}, period="day",
                                 report_date=date, knowledge_root=tmp_path / "no-knowledge")

        build = report_catalog.build_day_trajectory_directory

        def old_directory(saved, save):
            # Keep the saved calendar body intact and emulate the older, empty directory.
            return {**build({**saved, "body": {}}, save), "version": 2}

        with monkeypatch.context() as patch:
            if legacy_directory:
                patch.setattr(report_catalog, "build_day_trajectory_directory", old_directory)
            report = freeze(day, "2026-11-07T20:00:00+08:00")
        report_id = report["report_id"]
        body, = read_report_day(repo, report, day)["body"]["records"]
        original = report_objects.audit_bundle(repo, report_id)
        open_page = trajectory_page(repo, report_id)
        filtered_page = trajectory_page(repo, report_id, kind="body", query="日静息心率")
        assert open_page["facets"]["kinds"] == {"body": "身体"}
        assert open_page["items"] == filtered_page["items"]
        track, = filtered_page["items"]
        series_id = track["series_id"]
        detail = trajectory_detail(repo, report_id, series_id, date=day, record_ref=body["id"])
        item, = detail["items"]
        assert (item["record_ref"], item["date"], item["point"]["value"]) == ("health_sample:58", day, 58)
        assert item["row"] == body
        assert body["source_revision_id"] and body["source_name"] == "合成静息心率来源"
        empty = freeze("2026-11-05", "2026-11-07T20:00:00+08:00")
        assert trajectory_page(repo, empty["report_id"])["total"] == 0
        with pytest.raises(ValueError, match="report_trajectory_not_found"):
            trajectory_detail(repo, empty["report_id"], series_id)

        revision(repo, 58, "resting_heart_rate_bpm", 61, at, source="合成静息心率来源", available="2026-11-08T10:00:00+08:00")
        repo.conn.commit()
        new_report = freeze(day, "2026-11-08T20:00:00+08:00")
        new_item, = trajectory_detail(repo, new_report["report_id"], series_id, record_ref=body["id"])["items"]
        assert new_item["row"]["normalized_value"] == 61
        assert new_item["row"]["source_revision_id"] != body["source_revision_id"]
        run_count = repo.one("SELECT count(*) FROM analysis_run")[0]
        assert trajectory_detail(repo, load_report(repo, report_id)["report_id"], series_id, date=day, record_ref=body["id"]) == detail
        assert report_objects.audit_bundle(repo, report_id) == original
        assert repo.one("SELECT count(*) FROM analysis_run")[0] == run_count
