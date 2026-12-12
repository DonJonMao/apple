"""Exercise the signed, offline review with one controlled change per user."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review_reading import _today_body
from healthzip.ui.training_bridge import _session_body_reading
from tests import sleep_strength_fixture as sleep_import
from tests.integration.test_monthly_followup_handoff import START, _save_state
from tests.muscle_judgment_fixture import CHEST, seed_judgment_user, training_clock
from tests.pretraining_fixture_419 import sign

DATES = ("2026-11-10", "2026-11-16", "2026-11-21", "2026-11-25")
TIMES = {449: "7 小时 29 分", 450: "7 小时 30 分", 225: "3 小时 45 分"}

CASES = {f"{days}-{value}": {"days": days, "minutes": value} for days in (3, 4) for value in TIMES}
CASES.update({
    "partial": {"complete": False}, "unknown": {"complete": None},
    "other": {"source": "合成另一设备"}, "protocol": {"missing_protocol": True},
    "late": {"available_at": "2026-12-05T17:11:00+08:00"},
    "clock": {"time_precision": "date_only"}, "missing": {"minutes": None},
    "unclassified": {"declaration": False}, "ambiguous": {"extra_source": True},
    "fatigue": {"fatigue": 3}, "pain": {"pain": "reported"},
    "state_missing": {"fatigue": None}, "state_unknown": {"pain": "unknown"},
})


def signed_reading(repo, *, issue=True, days=3, minutes=225, missing_protocol=False, extra_source=False,
                   fatigue=0, pain="denied", **sleep_fields):
    reps = ((12, 11, 10, 8) if days == 4 else (12, 10, 8))
    seed = seed_judgment_user(repo, publication_dates=DATES[-days:], bench=reps, incline=reps, fly=reps)
    if minutes is not None:
        normal_import = sleep_import.import_json_payload

        def import_payload(payload, *args, **kwargs):
            if missing_protocol:
                payload["samples"][0].pop("protocol_id")
            return normal_import(payload, *args, **kwargs)

        with patch.object(sleep_import, "import_json_payload", import_payload):
            sleep_import.import_sleep(repo, datetime.fromisoformat(START), minutes, **sleep_fields)
        if extra_source:
            sleep_import.import_sleep(repo, datetime.fromisoformat(START), 449, source="第二个合成来源",
                                      namespace="second-stream", device="synthetic-other-watch")
    with training_clock(START):
        session = TrainingService(repo).start_session(template_id=seed["templates"][CHEST])
    if fatigue is not None:
        _save_state(repo, "2026-12-05T17:05:00+08:00", fatigue=fatigue, pain=pain, muscle="chest")
    return sign(repo, session) if issue else session


@pytest.fixture
def read(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def run(case):
        with closing(Repository(tmp_path / f"{case}.db")) as repo:
            return signed_reading(repo, **CASES[case])
    return run


def _sleep(review):
    return review["body"]["review_baselines"]["main_sleep"]


def _card(review):
    return next(card for card in _session_body_reading(review) if card["metric_id"] == "STATE-SLEEP-MAIN")


@pytest.mark.parametrize("n", [3, 4])
def test_duration_alone_does_not_change_completeness_or_training_decision(n, read):
    decisions = []
    for value, time in TIMES.items():
        review = read(f"{n}-{value}")
        row = _sleep(review)
        reading = review["today_reading"]
        text = reading["body"]
        assert row["status"] == "available" and row["value"] == value and row["baseline_median"] == 450
        assert row["baseline_daily_n"] == n and tuple(row["baseline_dates"]) == DATES[-n:]
        assert len(set(row["baseline_source_ids"])) == n
        assert not set(row["baseline_source_ids"]) & set(row["current_source_ids"])
        assert all(word in text for word in ("今天", "07:00", time, f"{n} 晚", TIMES[450], "常态"))
        assert all(word not in text for word in ("完整", "缺段", "缺失", "降载", "恢复充分", "进阶", "11 月"))
        if value == 225:
            assert "自评" in text and "热身" in text and "安排" in text
        assert _card(review)["observations"][0]["baseline"] == row
        decisions.append(tuple(reading[k] for k in ("headline", "brief", "action", "followup", "reassess")))
    assert len(set(decisions)) == 1


def test_declared_incomplete_and_unknown_completeness_are_distinct(read):
    for case, complete in (("partial", False), ("unknown", None)):
        review = read(case)
        text = review["today_reading"]["body"]
        row = _sleep(review)
        assert row["baseline_median"] is None and TIMES[450] not in text
        assert TIMES[225] in text and row["episode_complete"] is complete
        assert _card(review)["observations"][0]["baseline"]["episode_complete"] is complete
        if complete is False:
            assert "不完整" in text and "核对" in text
        else:
            assert "未知" in text and "不完整" not in text and "核对" not in text


@pytest.mark.parametrize("case, status", [("other", "insufficient_same_stream_days"), ("protocol", "unknown_protocol")])
def test_different_or_unknown_stream_has_no_comparison(read, case, status):
    review = read(case)
    row = _sleep(review)
    text = review["today_reading"]["body"]
    assert row["status"] == status and row["value"] == 225
    assert row["baseline_median"] is None and not row["baseline_source_ids"]
    assert TIMES[225] in text and TIMES[450] not in text and "完整" not in text and "核对记录" not in text
    assert "协议" in text and "不" in text


@pytest.mark.parametrize("case", ["missing", "clock", "unclassified", "late", "ambiguous"])
def test_no_false_time_or_inferred_current_duration(read, case):
    review = read(case)
    assert _sleep(review)["status"] == ("ambiguous_main_sleep" if case == "ambiguous" else "main_sleep_not_available")
    assert not review["today_reading"]["body"]
    assert _card(review)["observations"] == []


@pytest.mark.parametrize("case", ["fatigue", "pain", "state_missing", "state_unknown"])
def test_status_and_sleep_have_separate_effects(read, case):
    review = read(case)
    reading = review["today_reading"]
    assert TIMES[225] in reading["body"]
    assert not any(word in reading["body"] for word in ("完整", "不疲劳", "恢复充分", "继续训练"))
    if case in {"fatigue", "pain"}:
        assert ("疲劳" if case == "fatigue" else "不适") in reading["action"]
        assert "先处理" in reading["action"]


def test_future_fragment_does_not_leak_into_an_earlier_review(read):
    review = deepcopy(read("partial"))
    review["timezone"] = "Asia/Shanghai"
    _sleep(review)["at"] = "2026-12-05T17:11:00+08:00"
    assert not _today_body(review, review["actions"][0])


@pytest.mark.parametrize("legacy", [True, False])
@pytest.mark.parametrize("before_work", [True, False])
def test_old_sleep_projection_and_current_review_keep_first_work_boundary(tmp_path, monkeypatch, legacy, before_work):
    from healthzip.training.session_review import binding_as_of, load_review
    from healthzip.workflows import longitudinal
    from tests.integration.test_multi_period_boundaries import revision

    baselines = longitudinal._review_baselines

    def project(*args):
        saved = baselines(*args)
        if legacy:
            saved["main_sleep"].pop("episode_complete", None)
        return saved

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "binding.db")) as repo:
        with patch.object(longitudinal, "_review_baselines", project):
            saved = signed_reading(repo, minutes=449)
        assert ("episode_complete" in _sleep(saved)) != legacy
        service = TrainingService(repo)
        sid = saved["session_id"]
        target = service.get_session(sid)["exercises"][0]["sets"][0]
        arrival = "2026-12-05T17:11:00+08:00" if before_work else "2026-12-05T17:13:00+08:00"
        revision(repo, 97, "resting_heart_rate_bpm", 65, "2026-12-05T07:05:00+08:00", available=arrival)
        repo.conn.commit()
        with training_clock("2026-12-05T17:14:00+08:00"):
            service.edit_set(target["set_uuid"], {"completion_state": "completed", "load_value": 60,
                "load_unit": "kg", "reps": 9, "started_at": "2026-12-05T17:12:00+08:00",
                "ended_at": "2026-12-05T17:13:00+08:00"}, base_revision=target["revision"])
        binding = binding_as_of(repo, sid, cutoff_time="2026-12-05T17:15:00+08:00")
        assert binding["candidates"][0]["reason_codes"] == (["body_input_changed_before_boundary"] if before_work else [])
        assert binding["review_id"] == (None if before_work else saved["review_id"])
        assert load_review(repo, sid, saved["review_id"]) == saved


@pytest.mark.parametrize("prior_minutes", [[], [450]])
def test_no_personal_baseline_does_not_fill_a_default(tmp_path, monkeypatch, prior_minutes):
    from healthzip.workflows.longitudinal import body_context
    from tests.integration.test_monthly_followup_handoff import CHECK

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "new-user.db")) as repo:
        for day, value in zip(DATES, prior_minutes):
            sleep_import.import_sleep(repo, datetime.fromisoformat(day + "T17:00:00+08:00"), value)
        sleep_import.import_sleep(repo, datetime.fromisoformat(START), 225)
        body = body_context(repo, CHECK, {"mode": "prospective", "timezone": "Asia/Shanghai", "review_baselines": True})
        facts = {"body": body, "timezone": "Asia/Shanghai", "cutoff_time": CHECK}
        assert _sleep(facts)["baseline_daily_n"] == len(prior_minutes)
        assert _sleep(facts)["baseline_median"] is None
        text = _today_body(facts, {})
        assert TIMES[225] in text and "不足" in text and "中位数" not in text
        assert TIMES[450] not in text and "完整" not in text


def test_confirming_the_main_fragment_does_not_declare_a_missing_segment(tmp_path, monkeypatch):
    from healthzip.workflows.longitudinal import body_context
    from tests.final_sleep_zip_fixture import AFTER, BEFORE, ZONE, declaration_app, save_night
    from tests.integration.test_final_sleep_zip import populated

    monkeypatch.chdir(tmp_path)
    repo, source, _ = populated(tmp_path)
    path = repo.path
    repo.close()
    save_night(declaration_app(path), source)
    request = {"mode": "prospective", "timezone": ZONE, "review_baselines": True}
    with closing(Repository(path)) as repo:
        earlier = body_context(repo, BEFORE, request)
        assert earlier["review_baselines"]["main_sleep"]["status"] == "main_sleep_not_available"
        facts = {"body": body_context(repo, AFTER, request), "timezone": ZONE, "cutoff_time": AFTER}
        row = _sleep(facts)
        assert row["value"] == 420 and row["episode_complete"] is None
        assert row["baseline_median"] is None
        text = _today_body(facts, {})
        assert "7 小时" in text and "未知" in text and "不完整" not in text
