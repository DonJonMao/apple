"""Signed judgment lookup over frozen headers and the pretraining ledger."""
import json
from contextlib import closing
from datetime import datetime

import pytest

from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.training import session_review
from healthzip.training.service import TrainingService
from healthzip.workflows import report_objects
from healthzip.workflows.muscle_judgment import (
    _monthly_followup,
    _prior_judgments,
    _signed_followup,
)
from healthzip.workflows.muscle_judgment_reading import comparison_reading, monthly_followup_reading
from healthzip.workflows.period_report import create_report, load_report
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    INCLINE,
    ZONE,
    _session,
    seed_judgment_user,
    training_clock,
)

EARLIER = "2026-11-23T19:00:00+08:00"
ISSUED = "2026-11-23T20:00:00+08:00"
LATER = "2026-12-04T17:00:00+08:00"
COMPARISON_SCOPE = "same-workspace-scope"


def _entry(*, target=CHEST, kind="week", cutoff=EARLIER, comparison_scope=COMPARISON_SCOPE,
           timezone=ZONE, outcome="local_muscular_endurance", goal_revision="1"):
    return {"status": "completed", "target_id": target, "comparison_scope": comparison_scope,
            "direction": "improving", "confidence": "moderate", "judgment_scope": "target_tasks",
            "outcomes": [outcome], "scope": {"kind": kind, "cutoff_time": cutoff, "timezone": timezone},
            "attribution": {"declarations": [{"basis": "declared_training_target", "domain": outcome,
                                               "goal_revision": goal_revision}]}}


def _save_report(repo, identity, entry, *, issued=ISSUED, user="local", primary=None):
    if user == "local":
        details = report_objects.save_object(repo, "muscle-judgment", entry)
        reading = report_objects.save_object(repo, "report-reading-view", {
            "muscle_judgments": [{**entry, "details_ref": details}],
            **({"coach_summary": {"primary_action": primary}} if primary else {})})
        storage = {"storage_format": "frozen-report-references-2", "reading_ref": reading["$frozen_object"]}
    else:
        storage = {"muscle_judgments": [entry]}
    header = {"version": "joint-period-report-4.13.0", "report_id": identity, "period": entry["scope"]["kind"],
              "cutoff_time": entry["scope"]["cutoff_time"], **storage}
    repo.conn.execute("INSERT INTO joint_period_report VALUES (?,?,?,?,?)",
                      (identity, user, issued, json.dumps(header), f"# Frozen {identity}\n"))


def _save_review(repo, identity, entry, *, issued=ISSUED, user="local"):
    review = {"review_id": identity, "session_uuid": identity + "-session", "user_id": user,
              "cutoff_time": entry["scope"]["cutoff_time"], "muscle_judgments": [entry]}
    with training_clock(issued):
        TrainingService(repo, user_id=user)._mutate(
            "issue_session_pretraining_review", "session_pretraining_review", review["session_uuid"], {},
            lambda *_: {"status": "ready", "review": review, "review_id": identity},
            event_id=identity, invalidates=False)


@pytest.mark.parametrize("unrelated", [0, 11, 12, 30])
def test_report_lookup_is_independent_of_unrelated_frozen_count(tmp_path, monkeypatch, unrelated):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        _save_report(repo, "chest-week", _entry())
        for index in range(unrelated):
            _save_report(repo, f"back-{index}", _entry(target=BACK))
        reads = []
        original = report_objects.read_object

        def read_detail(repo, reference, **kwargs):
            result = original(repo, reference, **kwargs)
            reads.append(result["target_id"])
            return result

        monkeypatch.setattr(report_objects, "read_object", read_detail)
        previous, _ = _prior_judgments(repo, [_entry(kind="month", cutoff=LATER)], COMPARISON_SCOPE)
        assert previous[CHEST][1] == "chest-week"
        assert reads == [CHEST]


@pytest.mark.parametrize("next_kind", ["pretraining", "month"])
def test_review_lookup_is_independent_of_unrelated_frozen_count(tmp_path, next_kind):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        _save_review(repo, "chest-review", _entry(kind="pretraining"))
        for index in range(12):
            _save_review(repo, f"back-review-{index}", _entry(target=BACK, kind="pretraining"))
        previous, _ = _prior_judgments(repo, [_entry(kind=next_kind, cutoff=LATER)], COMPARISON_SCOPE)
        assert previous[CHEST][1] == "chest-review"


def test_prior_filters_user_context_goal_outcome_timezone_and_visibility_before_ranking(tmp_path):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        _save_report(repo, "same-signed-2026", _entry(), issued="2026-11-23T12:00:00+00:00")
        _save_report(repo, "earlier-signature", _entry(), issued="2026-11-23T19:30:00+08:00")
        _save_report(repo, "a-same-cutoff-and-signature", _entry())
        cutoff = "2026-12-01T19:00:00+08:00"
        issued = "2026-12-01T20:00:00+08:00"
        _save_report(repo, "foreign", _entry(cutoff=cutoff), issued=issued, user="other")
        _save_review(repo, "foreign-review", _entry(kind="pretraining", cutoff=cutoff), issued=issued, user="other")
        _save_report(repo, "other-context-or-source", _entry(cutoff=cutoff, comparison_scope="other"), issued=issued)
        _save_report(repo, "other-zone", _entry(cutoff=cutoff, timezone="UTC"), issued=issued)
        _save_report(repo, "revised-goal", _entry(cutoff=cutoff, goal_revision="2"), issued=issued)
        _save_report(repo, "different-outcome", _entry(cutoff=cutoff, outcome="local_muscle_morphology"), issued=issued)
        _save_report(repo, "postdated-report", _entry(cutoff=cutoff), issued="2026-12-05T10:00:00+08:00")
        _save_review(repo, "postdated-review", _entry(kind="pretraining", cutoff=cutoff), issued="2026-12-05T11:00:00+08:00")
        _save_report(repo, "future-cutoff", _entry(cutoff="2026-12-31T23:59:59+08:00"), issued=issued)
        current = _entry(kind="month", cutoff=LATER)
        for _ in range(2):
            previous, boundaries = _prior_judgments(repo, [current], COMPARISON_SCOPE)
            assert not boundaries and previous[CHEST][1] == "same-signed-2026"
        previous, _ = _prior_judgments(repo, [current], COMPARISON_SCOPE, user_id="other")
        assert previous[CHEST][1] == "foreign"
        previous, _ = _prior_judgments(repo, [{**current, "scope": {**current["scope"],
            "cutoff_time": "2026-12-06T15:00:00+08:00"}}], COMPARISON_SCOPE)
        assert previous[CHEST][1] == "postdated-review"


def test_lookup_distinguishes_first_late_and_incompatible_signatures(tmp_path):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        cases = [_entry(kind="month", cutoff=LATER)]
        assert _prior_judgments(repo, cases, COMPARISON_SCOPE) == ({}, {CHEST: {"status": "first"}})
        _save_report(repo, "later-signature", _entry(), issued="2026-12-05T10:00:00+08:00")
        assert _prior_judgments(repo, cases, COMPARISON_SCOPE) == ({}, {CHEST: {"status": "not_visible"}})
        _save_report(repo, "changed-goal", _entry(goal_revision="2"))
        result = _prior_judgments(repo, cases, COMPARISON_SCOPE)
        assert result == ({}, {
            CHEST: {"status": "incompatible", "reason_code": "comparison_goal_changed"}})
        assert comparison_reading({"status": "completed", "prior_comparison": result[1][CHEST]}) == (
            "本次适用的训练目标与前序不同，方向无法直接比较")


def test_prior_supports_frozen_content_without_reading_projection(tmp_path):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        judgment = report_objects.save_object(repo, "muscle-judgment", _entry(comparison_scope="legacy-path-digest"))
        content = report_objects.save_object(repo, "frozen-report-references-1", {
            "muscle_judgments": [judgment], "multi_period": {"$frozen_object": "not-opened"}})
        legacy = {"storage_format": "frozen-report-references-1", "content_ref": content["$frozen_object"],
                  "version": "joint-period-report-4.13.0", "report_id": "old-chest", "period": "month"}
        repo.conn.execute("INSERT INTO joint_period_report VALUES (?,?,?,?,?)",
                          ("old-chest", "local", ISSUED, json.dumps(legacy), "# Original frozen bytes\n"))
        previous, _ = _prior_judgments(repo, [_entry(kind="pretraining", cutoff=LATER)], COMPARISON_SCOPE,
                                      legacy_scope="legacy-path-digest")
        assert previous[CHEST][1] == "old-chest"


def test_pretraining_rechecks_frozen_monthly_action_alongside_closer_week(tmp_path, monkeypatch):
    def action(exercise_id, label):
        return {"exercise_id": exercise_id, "exercise": label, "position": 0,
                "condition": {"equipment_instance_id": exercise_id}}

    bench, incline = action(BENCH, "平板卧推"), action(INCLINE, "上斜哑铃卧推")
    kind = "repeat_original_conditions"
    month = {**_entry(kind="month"), "source_refs": {"M1": {"span_id": "frozen-original"}},
             "next_step": {"kind": kind, "exercise": bench}}
    primary = {"target_id": CHEST, "role": "signed", "exercise_id": BENCH, "kind": kind}
    original = {"id": "new-incline-set", "exercise_id": INCLINE, "exercise": incline["exercise"],
                "available_at": "2026-12-03T19:01:00+08:00", "occurred_at": "2026-12-03T19:00:00+08:00",
                "date": "2026-12-03", "value": 7, "unit": "次", "revision": 2}
    case = {**_entry(kind="pretraining", cutoff=LATER), "points": [original],
            "plan": [{**row, "applicability": "included_in_current_plan"} for row in (bench, incline)],
            "body": [{"record_refs": ["health_sample:71"]}]}
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        repo.conn.executemany("INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) "
                              "VALUES(?,?,?,'{}','test')", [
                                  ("health_sample", 71, "2026-12-03T10:00:00+08:00"),
                                  ("health_sample", 71, "2026-12-05T10:00:00+08:00"),
                                  ("subjective_log", 71, "2026-12-03T10:00:00+08:00"),
                              ])
        _save_report(repo, "frozen-month", month, primary=primary)
        _save_report(repo, "newer-week", _entry(cutoff="2026-11-27T22:00:00+08:00"),
                     issued="2026-11-27T22:01:00+08:00")
        _save_report(repo, "invisible-month", {**month, "scope": {**month["scope"], "cutoff_time": "2026-11-29T10:00:00+08:00"}},
                     issued="2026-12-05T10:00:00+08:00", primary={**primary, "exercise_id": INCLINE})
        monthly = {}
        previous, boundaries = _prior_judgments(repo, [case], COMPARISON_SCOPE, monthly_actions=monthly)
        assert not boundaries
        assert previous[CHEST][1] == "newer-week"
        assert monthly[CHEST][0] == "frozen-month"
        authority = [True]
        monkeypatch.setattr("healthzip.knowledge.muscle_judgment.muscle_judgment_evidence_current",
                            lambda *args, **kwargs: authority[0])
        previous_action = _monthly_followup(repo, case, monthly[CHEST], None, "loopback", "local")
        assert previous_action["plan_compatible"]
        assert previous_action["new_record_ids"] == [original["id"]]
        assert previous_action["changed_body_ids"] == ["health_sample:71"]
        assert [update["available_at"] for update in previous_action["source_revisions"]] == ["2026-12-03T10:00:00+08:00"]
        current = {**case, "next_step": {"kind": kind, "exercise": incline, "reason_records": ["P1"]},
                   "personal_refs": {"P1": original}}
        continuation = _signed_followup(current, previous_action)
        assert continuation["status"] == "changed"
        assert continuation["cited_updates"][0]["set_revision"] == 2
        reading = monthly_followup_reading({**current, "monthly_action_followup": continuation})
        assert reading["report_id"] == "frozen-month"
        assert reading["records"] == ["P1"]
        assert "2026-12-03" in reading["text"] and "7 次" in reading["text"]
        replanned = _monthly_followup(repo, {**case, "plan": case["plan"][1:]}, monthly[CHEST], None, "loopback", "local")
        assert not replanned["plan_compatible"] and not replanned["in_plan"]
        authority[0] = False
        assert _monthly_followup(repo, case, monthly[CHEST], None, "loopback", "local") is None


@pytest.mark.parametrize(("bench_reps", "incline_reps", "new_load", "baseline_change", "later_month", "status", "actions"), [
    (8, 9, None, None, False, "both_up", ("up", "up")),
    (8, 9, None, None, True, "both_up", ("up", "up")),
    (8, 5, None, None, False, "diverged", ("up", "down")),
    (5, 4, None, None, False, "both_down", ("down", "down")),
    (8, None, None, None, False, "partial", ("up", "pending")),
    (5, 5, 62.5, None, False, "conditions_changed", ("conditions_changed", "down")),
    (None, None, None, None, False, "pending", ("pending", "pending")),
    (None, None, None, "revised", False, "conditions_changed", ("conditions_changed", "pending")),
    (8, 9, None, "set_withdrawn", False, "conditions_changed", ("up", "conditions_changed")),
    (None, None, None, "session_withdrawn", False, "conditions_changed", ("conditions_changed", "conditions_changed")),
])
def test_monthly_finding_replays_two_independent_observations_through_normal_training_review(
        tmp_path, monkeypatch, bench_reps, incline_reps, new_load, baseline_change, later_month, status, actions):
    from healthzip.training.semantics import timestamp

    source_cutoff = "2026-12-10T16:00:00+08:00"
    review_time = "2027-02-12T16:00:00+08:00" if later_month else "2026-12-12T16:00:00+08:00"
    class ReportClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant(source_cutoff).astimezone(tz)

    monkeypatch.setattr("healthzip.workflows.period_report.datetime", ReportClock)
    monkeypatch.setattr(session_review, "timestamp", lambda value=None: timestamp(value) if value is not None else review_time)
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        fixture = seed_judgment_user(repo, through="2026-10-18")
        days = ("2026-12-02", "2026-12-04", "2026-12-07", "2026-12-09")
        for day, bench, incline in zip(days, (11, 8, 7, 6), (10, 8, 7, 6), strict=True):
            last_actual = _session(repo, day, {BENCH: bench, INCLINE: incline}, order=(BENCH, INCLINE), target=CHEST)
        report = create_report(repo, {"cutoff_time": source_cutoff, "timezone": ZONE}, period="month",
                               display_count=2, knowledge_root=tmp_path / "absent")
        identity, original = report["report_id"], report["markdown"]
        focus = report["coach_summary"]["next_observation"]
        assert {row["exercise_id"] for row in focus["actions"]} == {BENCH, INCLINE}
        assert [row["baseline"]["value"] for row in focus["actions"]] == [6, 6]

        service = TrainingService(repo)
        if baseline_change:
            with training_clock("2026-12-11T16:00:00+08:00"):
                bench = last_actual[BENCH]
                if baseline_change == "revised":
                    service.edit_set(bench["set_uuid"], {"reps": 7}, base_revision=bench["revision"])
                elif baseline_change == "set_withdrawn":
                    incline = last_actual[INCLINE]
                    service.delete_set(incline["set_uuid"], base_revision=incline["revision"])
                else:
                    session = service.get_session(bench["session_id"])
                    service.delete_session(session["id"], base_revision=session["revision"])
        if bench_reps is not None:
            values = {BENCH: bench_reps, **({INCLINE: incline_reps} if incline_reps is not None else {})}
            current = _session(repo, "2026-12-11", values, order=tuple(values), target=CHEST)
            if new_load:
                with training_clock("2026-12-11T20:00:00+08:00"):
                    bench = current[BENCH]
                    changed = service.edit_set(bench["set_uuid"], {"load_value": new_load}, base_revision=bench["revision"])
        with training_clock(review_time):
            draft = service.start_session(template_id=fixture["templates"][CHEST])
            plan = session_review.plan_revision(service.get_session(draft["id"]))
            request = session_review.capture_request(repo, draft["id"], request_id="observation-before-work",
                                                     knowledge_root=tmp_path / "absent", timezone_name=ZONE)
            issued = session_review.issue_review(repo, request)
        assert issued["status"] == "ready"
        assert session_review.plan_revision(service.get_session(draft["id"])) == plan
        reading = issued["review"]["monthly_observation"]
        assert load_report(repo, identity)["markdown"] == original
        assert load_report(repo, identity)["coach_summary"]["next_observation"] == focus
        assert session_review.load_review(repo, draft["id"], issued["review_id"])["monthly_observation"] == reading
        assert not any(row.get("audit", {}).get("model_calls") for row in issued["review"]["muscle_judgments"])
        newer = create_report(repo, {"cutoff_time": review_time, "timezone": ZONE}, period="month",
                              display_count=2, knowledge_root=tmp_path / "absent")
        newer_summary = load_report(repo, newer["report_id"])["coach_summary"]
        update = newer_summary["observation_update"]
        assert update["report_id"] == reading["report_id"] and update["finding_id"] == reading["finding_id"]
        assert update["status"] == reading["status"]
        assert [row["statement"] for row in update["actions"]] == [row["statement"] for row in reading["actions"]]
        if later_month:
            assert newer_summary["sessions"] == 0 and not newer_summary["parts"]
            assert [row["observation"]["date"] for row in update["actions"]] == ["2026-12-11"] * 2
        assert load_report(repo, identity)["markdown"] == original

    assert reading["report_id"] == identity and reading["finding_id"] == focus["finding_id"]
    assert reading["status"] == status
    by_exercise = {row["exercise_id"]: row for row in reading["actions"]}
    assert tuple(by_exercise[key]["state"] for key in (BENCH, INCLINE)) == actions
    assert [row["baseline"] for row in reading["actions"]] == [row["baseline"] for row in focus["actions"]]
    if new_load:
        action = by_exercise[BENCH]
        assert action["observation"]["record_id"] == changed["set_uuid"]
        assert action["observation"]["revision"] == changed["revision"]
        assert "load" in action["changed_conditions"] and "62.5 kg × 5 次" in action["statement"]
    if baseline_change == "revised":
        bench = by_exercise[BENCH]
        assert bench["observation"] is None and "baseline_revised" in bench["changed_conditions"]
        assert bench["baseline"]["value"] == 6
    if baseline_change in {"set_withdrawn", "session_withdrawn"}:
        assert "baseline_withdrawn" in by_exercise[INCLINE]["changed_conditions"]
        if baseline_change == "session_withdrawn":
            assert "baseline_withdrawn" in by_exercise[BENCH]["changed_conditions"]
        else:
            assert by_exercise[INCLINE]["observation"]["value"] == 9
