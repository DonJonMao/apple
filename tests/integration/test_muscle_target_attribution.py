"""J08 changes target evidence while originals and previously signed results stay frozen."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import session_review
from healthzip.training.service import TrainingError, TrainingService
from healthzip.training.target_attribution import (
    target_attribution_corrections,
    target_attribution_options,
)
from healthzip.workflows.muscle_judgment_reading import workbench_reading
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.integration.test_muscle_judgment_issuance import _SIGNED_AT, _new_review, _runtime
from tests.integration.test_muscle_judgment_issuance import seeded as seeded
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    PULLDOWN,
    ROW,
    WEEK_CUTOFF,
    ZONE,
    _items,
    _session,
    training_clock,
)
from tests.muscle_judgment_model_fixture import controlled_response, expand_timeline_records

SHOULDER = "muscle.deltoid"
CORRECTED_AT = "2026-11-29T12:00:00+08:00"
TINY_INTERVAL_BEFORE_CORRECTION = "2026-11-29T11:59:59.999999+08:00"


def _originals(entry):
    return {row["id"] for row in entry["input_record_refs"].values()}


def test_attribution_signed_cutoffs_target_specific_reuse_and_pretraining(seeded, monkeypatch):
    database, knowledge, fixture = seeded
    calls = []

    def adjudicate(_endpoint, _config, body, _timeout):
        calls.append(body)
        return controlled_response(body, direction="indeterminate")

    runtime = _runtime(adjudicate)
    with closing(Repository(database)) as repo:
        service = TrainingService(repo)
        for day, reps in (("2026-11-06", 9), ("2026-11-13", 10), ("2026-11-27", 10)):
            _session(repo, day, {BENCH: reps, INCLINE: reps, FLY: reps}, order=(BENCH, INCLINE, FLY),
                     target=SHOULDER, representative=BENCH)
        for day, reps in (("2026-11-11", 9), ("2026-11-18", 10), ("2026-11-25", 11)):
            _session(repo, day, {PULLDOWN: reps, ROW: reps}, order=(PULLDOWN, ROW), target=BACK,
                     representative=PULLDOWN)
        with training_clock("2026-11-29T11:00:00+08:00"):
            shoulder = service.create_template("合成肩部安排", _items((BENCH,), SHOULDER),
                                               template_goals={"muscle_target_ids": [SHOULDER]})
        fixture["templates"][SHOULDER] = shoulder["id"]
        moved = service.get_set(fixture["records"]["2026-11-23"][BENCH]["set_uuid"])

    def issue(name, cutoff=WEEK_CUTOFF):
        with closing(Repository(database)) as repo:
            report = create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period="week", knowledge_root=knowledge,
                                   judgment_request=runtime, request_id=name)
            return report, {target: read_muscle_judgment(repo, report, target) for target in (CHEST, SHOULDER, BACK)}

    signed, before = issue("before-attribution-arrived")
    assert all(item["status"] == "completed" for item in before.values()) and len(calls) == 3
    assert moved["set_uuid"] in _originals(before[CHEST]) and moved["set_uuid"] not in _originals(before[SHOULDER])

    with closing(Repository(database)) as repo, training_clock(CORRECTED_AT):
        service = TrainingService(repo)
        assert target_attribution_options(service, moved, cutoff_time=CORRECTED_AT)["target_ids"] == [CHEST]
        params = {"base_revision": moved["revision"], "attribution_revision": 0, "event_id": "J08-correction"}
        change = service.correct_set_target_attribution(moved["set_uuid"], CHEST, SHOULDER, **params)
        assert service.correct_set_target_attribution(moved["set_uuid"], CHEST, SHOULDER, **params)["replayed"]
        stale = {**params, "event_id": "J08-stale-request"}
        with pytest.raises(TrainingError, match="部位归属已变化"):
            service.correct_set_target_attribution(moved["set_uuid"], CHEST, BACK, **stale)
        assert service.get_set(moved["set_uuid"]) == moved
        assert target_attribution_corrections(service, cutoff_time=TINY_INTERVAL_BEFORE_CORRECTION,
                                              set_ids={moved["set_uuid"]}) == {}
        current = target_attribution_options(service, moved, cutoff_time=CORRECTED_AT)
        assert current["target_ids"] == [SHOULDER] and current["revision"] == 1
    assert len(calls) == 3

    with ThreadPoolExecutor(max_workers=2) as executor:
        twins = list(executor.map(issue, ["after-attribution-arrived", "after-attribution-arrived"]))
    corrected, after = twins[0]
    assert twins[1][0]["report_id"] == corrected["report_id"] != signed["report_id"]
    assert all(item["status"] == "completed" for item in after.values())
    assert len(calls) == 5 and after[BACK]["audit"]["cache_hit"] and after[BACK]["audit"]["model_calls"] == 0
    assert moved["set_uuid"] not in _originals(after[CHEST]) and moved["set_uuid"] in _originals(after[SHOULDER])
    for target, kind in ((CHEST, "moved_out"), (SHOULDER, "moved_in")):
        entries = after[target]["target_attribution_changes"]
        assert [(item["set_uuid"], item["event_id"], item["change_kind"]) for item in entries] == [
            (moved["set_uuid"], change["event_id"], kind)]

    with closing(Repository(database)) as repo:
        assert load_report(repo, signed["report_id"])["markdown"].encode() == signed["markdown"].encode()
    _, historically = issue("replay-before-available", TINY_INTERVAL_BEFORE_CORRECTION)
    assert moved["set_uuid"] in _originals(historically[CHEST])
    assert moved["set_uuid"] not in _originals(historically[SHOULDER])

    shoulder_draft, captured = _new_review(seeded, monkeypatch, runtime, target=SHOULDER)
    with closing(Repository(database)) as repo:
        review = session_review.issue_review(repo, captured, judgment_request=runtime)
        assert review["status"] == "ready"
        entry, = review["review"]["muscle_judgments"]
        assert entry["target_id"] == SHOULDER and moved["set_uuid"] in _originals(entry)
        with training_clock("2026-12-02T20:00:00+08:00"):
            TrainingService(repo).end_session(shoulder_draft["id"])
    _, captured = _new_review(seeded, monkeypatch, runtime, target=CHEST, request_id="chest-after-correction",
                              at="2026-12-03T17:00:00+08:00")
    with closing(Repository(database)) as repo:
        review = session_review.issue_review(repo, captured, judgment_request=runtime)
        assert review["status"] == "ready"
        entry, = review["review"]["muscle_judgments"]
        assert entry["target_id"] == CHEST and moved["set_uuid"] not in _originals(entry)


def test_losing_only_work_group_leaves_visible_receipt_without_model_call(seeded):
    database, knowledge, _ = seeded
    with closing(Repository(database)) as repo:
        original = _session(repo, "2026-11-27", {BENCH: 9}, order=(BENCH,), target=SHOULDER)[BENCH]
        service = TrainingService(repo)
        with training_clock("2026-11-28T23:00:00+00:00"):
            change = service.correct_set_target_attribution(original["set_uuid"], SHOULDER, CHEST,
                base_revision=original["revision"], attribution_revision=0)
    calls = []

    def adjudicate(_endpoint, _config, body, _timeout):
        calls.append(body)
        return controlled_response(body, direction="indeterminate")

    with closing(Repository(database)) as repo:
        report = create_report(repo, {"cutoff_time": WEEK_CUTOFF, "timezone": ZONE}, period="week", knowledge_root=knowledge,
                               judgment_request=_runtime(adjudicate), request_id="old-target-loses-only-group")
        chest = read_muscle_judgment(repo, report, CHEST)
        old = read_muscle_judgment(repo, report, SHOULDER)
    assert len(calls) == 1 and original["set_uuid"] in _originals(chest)
    assert old["status"] == "unavailable" and old["reason_code"] == "no_personal_observations"
    assert not old.get("input_record_refs")
    assert old["target_attribution_changes"][0]["event_id"] == change["event_id"]
    assert old["target_attribution_changes"][0]["change_kind"] == "moved_out"
    assert old["target_attribution_changes"][0]["recorded_at"] == "2026-11-28T23:00:00+00:00"
    local_dates = "更正记录日期 2026-11-29 · 实际日期 2026-11-27"
    assert local_dates in report["markdown"]
    reading, = workbench_reading([old], knowledge)
    assert local_dates in reading["attribution_changes"][0]


def test_attribution_written_during_unrelated_model_call_reuses_result_on_atomic_retry(seeded):
    database, knowledge, fixture = seeded
    moved = fixture["records"]["2026-11-23"][BENCH]
    with closing(Repository(database)) as repo:
        for day, reps in (("2026-11-13", 9), ("2026-11-27", 10)):
            _session(repo, day, {BENCH: reps, INCLINE: reps}, order=(BENCH, INCLINE), target=SHOULDER)
        for day, reps in (("2026-11-18", 10), ("2026-11-25", 11)):
            _session(repo, day, {PULLDOWN: reps, ROW: reps}, order=(PULLDOWN, ROW), target=BACK,
                     representative=PULLDOWN)
    calls = []

    def adjudicate(_endpoint, _config, payload, _timeout):
        target = json.loads(payload["messages"][1]["content"])["case"]["target"]
        calls.append(target)
        if target == "背阔肌" and calls.count(target) == 1:
            with closing(Repository(database)) as writer, training_clock(CORRECTED_AT):
                TrainingService(writer).correct_set_target_attribution(moved["set_uuid"], CHEST, SHOULDER,
                    base_revision=moved["revision"], attribution_revision=0, event_id="correction-inflight-back")
        return controlled_response(payload, direction="indeterminate")

    runtime = _runtime(adjudicate)

    def issue(repo):
        return create_report(repo, {"cutoff_time": WEEK_CUTOFF, "timezone": ZONE}, period="week", knowledge_root=knowledge,
                             judgment_request=runtime, request_id="correction-atomic-retry")

    with closing(Repository(database)) as repo:
        with pytest.raises(ValueError, match="concurrent_joint_report_inputs_changed_retry_required"):
            issue(repo)
        assert repo.conn.execute("SELECT count(*) FROM joint_period_report").fetchone()[0] == 0
        retried = issue(repo)
        assert repo.conn.execute("SELECT count(*) FROM joint_period_report").fetchone()[0] == 1
        back = read_muscle_judgment(repo, retried, BACK)
        chest = read_muscle_judgment(repo, retried, CHEST)
        shoulder = read_muscle_judgment(repo, retried, SHOULDER)
    assert back["status"] == "completed" and back["audit"]["cache_hit"] and back["audit"]["model_calls"] == 0
    assert calls.count("背阔肌") == 1
    assert moved["set_uuid"] not in _originals(chest) and moved["set_uuid"] in _originals(shoulder)


def test_refrozen_prior_report_identity_invalidates_later_target_cache(seeded):
    database, knowledge, fixture = seeded
    moved = fixture["records"]["2026-11-23"][BENCH]
    earlier_cutoff = "2026-11-24T23:59:59+08:00"
    with closing(Repository(database)) as repo:
        for day, reps in (("2026-11-13", 9), ("2026-11-22", 10)):
            _session(repo, day, {BENCH: reps, INCLINE: reps}, order=(BENCH, INCLINE), target=SHOULDER)
        for day, reps in (("2026-11-11", 9), ("2026-11-18", 10), ("2026-11-25", 11)):
            _session(repo, day, {PULLDOWN: reps, ROW: reps}, order=(PULLDOWN, ROW), target=BACK,
                     representative=PULLDOWN)
    calls = []

    def adjudicate(_endpoint, _config, payload, _timeout):
        calls.append(json.loads(payload["messages"][1]["content"])["case"]["target"])
        return controlled_response(payload, direction="indeterminate")

    runtime = _runtime(adjudicate)

    def issue(name, cutoff, *, signed_at=None):
        token = _SIGNED_AT.set(signed_at or cutoff)
        try:
            with closing(Repository(database)) as repo:
                report = create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period="week", knowledge_root=knowledge,
                                       judgment_request=runtime, request_id=name)
                return report, read_muscle_judgment(repo, report, BACK)
        finally:
            _SIGNED_AT.reset(token)

    earlier, earlier_back = issue("prior-before-correction", earlier_cutoff)
    _, current_back = issue("today-before-correction", WEEK_CUTOFF)
    assert current_back["prior_report_id"] == earlier["report_id"]
    with closing(Repository(database)) as writer, training_clock("2026-11-24T13:00:00+08:00"):
        TrainingService(writer).correct_set_target_attribution(moved["set_uuid"], CHEST, SHOULDER,
            base_revision=moved["revision"], attribution_revision=0, event_id="J08-correct-earlier-target")
    corrected_earlier, corrected_earlier_back = issue("prior-after-correction", earlier_cutoff,
                                                      signed_at="2026-11-25T00:00:00+08:00")
    _, corrected_current_back = issue("today-after-correction", WEEK_CUTOFF)
    assert earlier_back["evidence_digest"] == corrected_earlier_back["evidence_digest"]
    assert current_back["evidence_digest"] == corrected_current_back["evidence_digest"]
    assert corrected_current_back["prior_report_id"] == corrected_earlier["report_id"] != earlier["report_id"]
    assert corrected_current_back["audit"]["payload_sha256"] == current_back["audit"]["payload_sha256"]
    assert not corrected_current_back["audit"]["cache_hit"] and corrected_current_back["audit"]["model_calls"] == 1
    assert calls.count("背阔肌") == 3


def test_cited_original_outside_display_window_opens_frozen_revision(seeded):
    database, knowledge, fixture = seeded

    def adjudicate(_endpoint, _config, body, _timeout):
        packet = json.loads(body["messages"][1]["content"])
        case = packet["case"]
        records = expand_timeline_records(case)
        older = next(alias for alias, point in records.items() if point["relative_day"] == -39)
        other_series, comparison = next((alias, option) for alias, option in case["comparisons"].items()
            if "down" in option["pattern_options"] and older in (option.get("originals") or [
                row[0] for row in case["tracks"].get(option.get("track"), {}).get("timeline", ())]))
        method = next(alias for source in packet["sources"].values() for alias, claim in source["method_claims"].items()
                      if claim["topic"] == "specificity")
        incline = next(alias for alias, label in case["exercises"].items() if label == "上斜哑铃卧推")
        answer = controlled_response(body, action=incline)
        weight = "representative" if "representative" in comparison["weight_options"] else "matched"
        answer["evidence"]["exception"] = {"comparison": other_series, "pattern": "down", "weight": weight, "method": method}
        return answer

    with closing(Repository(database)) as repo:
        outside = _session(repo, "2026-10-21", {ROW: 9}, order=(ROW,), target=CHEST)[ROW]
        _session(repo, "2026-10-24", {ROW: 8}, order=(ROW,), target=CHEST)
        report = create_report(repo, {"cutoff_time": WEEK_CUTOFF, "timezone": ZONE}, period="week", display_count=2,
                               knowledge_root=knowledge, judgment_request=_runtime(adjudicate),
                               request_id="short-frozen-citations")
        judgment = read_muscle_judgment(repo, report, CHEST)
        assert judgment["status"] == "completed"
        identities = {fixture["records"]["2026-10-19"][exercise]["set_uuid"] for exercise in (BENCH, INCLINE, FLY)}
        cited = [point for point in judgment["personal_refs"].values() if point["date"] == "2026-10-19"]
        assert {point["id"] for point in cited} == identities

        def detail(point, **override):
            location = {"series_id": point["series_id"], "date": point["date"],
                        "session_id": point["session_id"], "record_ref": point["id"]}
            return trajectory_detail(repo, report["report_id"], **{**location, **override})

        normal = trajectory_detail(repo, report["report_id"], cited[0]["series_id"])
        assert normal["total"] == 2 and {item["date"] for item in normal["items"]} == {"2026-11-16", "2026-11-23"}
        for point in cited:
            found = detail(point)
            item, = found["items"]
            assert found["judgment_evidence_only"] and item["row"]["revision"] == point["revision"]
            assert item["record_ref"] == point["id"] and item["row"]["reps"] == point["reps"]
            for wrong in ({"date": "2026-10-20"}, {"session_id": -1}, {"series_id": "wrong-series"}):
                with pytest.raises(ValueError, match="report_(original_record|trajectory)_not_found"):
                    detail(point, **wrong)

        ordinary_point = next(point for point in judgment["personal_refs"].values() if point["date"] == "2026-11-23")
        assert not detail(ordinary_point).get("judgment_evidence_only")
        absent = next(point for point in judgment["personal_refs"].values() if point["id"] == outside["set_uuid"])
        with pytest.raises(ValueError, match="report_trajectory_not_found"):
            trajectory_detail(repo, report["report_id"], absent["series_id"])
        assert detail(absent)["items"][0]["row"]["revision"] == outside["revision"]
        prior = cited[0]
        service = TrainingService(repo)
        with training_clock("2026-12-01T11:00:00+08:00"):
            revised = service.edit_set(prior["id"], {"reps": 19}, base_revision=prior["revision"])
        assert revised["revision"] > prior["revision"]
        assert detail(prior)["items"][0]["row"]["revision"] == prior["revision"]
        assert detail(prior)["items"][0]["row"]["reps"] == prior["reps"]
        assert load_report(repo, report["report_id"])["markdown"].encode() == report["markdown"].encode()
