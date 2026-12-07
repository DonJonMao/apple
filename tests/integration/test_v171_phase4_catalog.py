import json
from contextlib import closing

import pytest

from healthzip.analytics.training_performance import build_performance_profiles
from healthzip.db.repository import Repository
from healthzip.science.contracts import Window
from healthzip.training.service import TrainingService
from healthzip.workflows import report_objects
from healthzip.workflows.multi_period import calendar_windows, strength_facts
from healthzip.workflows.report_catalog import (
    build_report_finding_links,
    report_finding_links,
    report_history_page,
    trajectory_detail,
    trajectory_page,
)
from healthzip.workflows.report_reading import strength_findings
from tests.integration.test_multi_period_boundaries import clock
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
