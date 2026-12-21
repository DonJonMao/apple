"""The same committed training facts must back every view of one window."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.analytics import all_analysis, core, p1, persist_analysis, training_progress
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.workbench import execute_command


def completed(service, name="first", *, repetitions=8):
    session = service.start_session(name)
    exercise = service.add_exercise(session["id"], "psa.ex.smith_incline_press",
        {"load_basis": "external_total_kg", "load_basis_confirmed": True})
    draft = service.add_set(exercise["id"])
    return execute_command(service, name, "save_set", {
        "set_id": draft["set_uuid"], "base_revision": draft["revision"], "complete": True,
        "changes": {"reps": repetitions, "load_value": 60, "load_unit": "kg"}}, {})["data"]


def assert_confirmed(quality, expected, status):
    facts = {item["metric"]: item["value"] for item in quality["card"]["facts"]}
    assert quality["card"]["status"] == status
    assert facts["work_sets"] == (len(expected) if expected else None)
    assert [s["volume_kg"] for s in quality["sessions"]] == expected
    assert sum(group["records"] for group in quality["series"]) == len(expected)
    assert len(quality["sets"]) == len(expected)


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_disputed_deletion_keeps_original_without_counting_it(tmp_path, monkeypatch, choice):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "pending.sqlite")) as repo:
        service = TrainingService(repo)
        row = completed(service)
        uid = row["set_uuid"]
        edit = service.edit_set(uid, {"reps": 9}, base_revision=row["revision"])
        before = all_analysis(repo, 7)
        assert_confirmed(before["strength_quality"], [540], "provisional")
        persist_analysis(repo, before)
        assert repo.one("SELECT value FROM daily_feature WHERE metric='strength_volume'")[0] == 540
        dispute = service.delete_set(uid, base_revision=row["revision"])
        view = all_analysis(repo, 7, include_periods=True)
        for quality in (view["strength_quality"], view["week_report"]["strength"],
                        view["month_report"]["strength"], p1.strength_quality(repo)):
            assert_confirmed(quality, [], "conflicted")
            assert "待核" in quality["card"]["summary"]
            pending, = quality["pending"]
            assert pending["set_uuid"] == uid and pending["volume_kg"] == 540
            assert pending["revision"] == edit["revision"]
            assert pending["reason"] == "unresolved_record_conflict"
        assert view["strength"]["card"]["status"] == "conflicted"
        assert not view["strength"]["groups"] and not view["body_state_strength"]["joins"]
        assert not p1.body_state_strength(repo)["sessions"]
        persist_analysis(repo, view)
        assert not repo.one("SELECT * FROM daily_feature WHERE metric='strength_volume'")
        service.resolve_conflict(dispute["conflict_id"], choice=choice, expected_revision=edit["revision"])
        updated = all_analysis(repo, 7)
        if choice == "keep_current":
            assert_confirmed(updated["strength_quality"], [540], "provisional")
            assert updated["strength"]["card"]["status"] == "valid"
        else:
            assert_confirmed(updated["strength_quality"], [], "not_imported")
            assert updated["strength"]["card"]["status"] == "insufficient"


def test_mixed_disputed_and_confirmed_revisions_and_persistence(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "mixed.sqlite")) as repo:
        service = TrainingService(repo)
        row = completed(service)
        service.edit_set(row["set_uuid"], {"reps": 9}, base_revision=row["revision"])
        service.delete_set(row["set_uuid"], base_revision=row["revision"])
        valid = completed(service, "second", repetitions=5)
        view = all_analysis(repo, 7)
        assert_confirmed(view["strength_quality"], [300], "partial")
        assert [p["set_uuid"] for p in view["strength_quality"]["pending"]] == [row["set_uuid"]]
        assert [s["source_set_ids"] for s in view["body_state_strength"]["sessions"]] == [[valid["id"]]]
        metric = view["v13"]["metrics"]["STR-01"]
        assert metric["value"]["completed_work_parent_sets"] == 1
        assert metric["data_status"] == "partial"
        assert "unresolved_input_conflict_excluded" in metric["reason_codes"]
        assert view["strength"]["card"]["status"] == "partial"
        persist_analysis(repo, view)
        cached, = repo.rows("SELECT * FROM daily_feature WHERE metric='strength_volume'")
        assert cached["value"] == 300
        assert cached["quality_state"] == "partial"


def test_only_shared_window_reused_pretraining_cutoffs_stay_independent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "reuse.sqlite")) as repo:
        service = TrainingService(repo)
        completed(service)
        completed(service, "second")
        counts = Counter()

        def counted(func):
            def run(*args, **kwargs):
                counts[func.__name__, kwargs.get("cutoff_time")] += 1
                return func(*args, **kwargs)
            return run

        for module, name in [(p1, "strength_quality"), (p1, "body_state"),
                             (core, "sleep_analysis"), (core, "heart_analysis")]:
            monkeypatch.setattr(module, name, counted(getattr(module, name)))
        view = all_analysis(repo, 60, include_periods=True)
        assert view["heart"]["cards"] and view["sleep"]["card"]
        assert counts["strength_quality", None] == counts["body_state", None] == 3
        assert not sum(n for (name, _), n in counts.items() if name in ("sleep_analysis", "heart_analysis"))
        cutoffs = [n for (name, cutoff), n in counts.items() if name == "body_state" and cutoff]
        assert sorted(cutoffs) == [3, 3]
        assert core.heart_analysis(repo)["cards"] and core.sleep_analysis(repo)["card"]


def test_concurrent_edit_does_not_mix_versions_inside_analysis(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "versions.sqlite")) as repo:
        row = completed(TrainingService(repo))
        original = p1.strength_quality

        def edit_and_finish(*args, **kwargs):
            with closing(Repository(repo.path)) as other:
                TrainingService(other).edit_set(row["set_uuid"], {"reps": 9}, base_revision=row["revision"])
            return original(*args, **kwargs)

        with monkeypatch.context() as once:
            once.setattr(p1, "strength_quality", edit_and_finish)
            view = all_analysis(repo, 7)
        assert_confirmed(view["strength_quality"], [480], "provisional")
        assert view["v13"]["metrics"]["STR-04"]["value"]["groups"][0]["sum_kg_reps"] == 480
        persist_analysis(repo, view)
        assert repo.one("SELECT count(*) FROM analysis_run")[0] >= 1
        assert not repo.one("SELECT * FROM daily_feature WHERE metric='strength_volume'")
        assert_confirmed(all_analysis(repo, 7)["strength_quality"], [540], "provisional")


def test_explicit_empty_strength_is_a_result_even_with_real_reference(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "empty.sqlite")) as repo:
        svc = TrainingService(repo)
        equipment = svc.create_equipment("Synthetic bar", "barbell")
        action = svc.add_exercise(svc.start_session()["id"], "psa.ex.barbell_bench_press", {
            "equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
            "load_basis_confirmed": True, "settings_confirmed": True, "side": "both",
            "repetition_semantics": "simultaneous", "rom_protocol": "full", "reference_protocol": {
                "protocol_id": "synthetic", "version": "1", "reference_policy_id": "first-work-set",
                "effort_protocol": "user-planned", "tempo": "controlled", "rest_protocol": "recorded"}})
        draft = svc.add_set(action["id"], {"completion_state": "draft", "reference_set": True})
        svc.edit_set(draft["set_uuid"], {"completion_state": "completed", "reps": 8,
            "load_value": 60, "load_unit": "kg", "quality_status": "acceptable", "rir": 2,
            "started_at": datetime.now(timezone.utc).isoformat(), "ended_at": datetime.now(timezone.utc).isoformat()},
            base_revision=draft["revision"])
        cutoff = datetime.now(timezone.utc) + timedelta(seconds=1)
        args = dict(window_start=(cutoff - timedelta(days=1)).isoformat(), window_end=cutoff.isoformat(),
                    cutoff_time=cutoff.isoformat())
        calls = []
        real = training_progress.strength_facts

        def counted(*args, **kwargs):
            strength, changes = real(*args, **kwargs)
            calls.append(len(strength))
            return strength, changes

        monkeypatch.setattr(training_progress, "strength_facts", counted)
        for supplied in ({}, {"strength": []}, {"strength": (), "sleep_strength": {}, "session_context": {}}):
            fact = training_progress.build_training_longitudinal_profile(repo, **args, **supplied)
            assert fact["coverage"]["performance"]["independent_reference_observations"] == 1
            assert calls == [1]


def test_empty_missing_and_confirmed_zero_are_distinct_and_owner_scoped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "owners.sqlite")) as repo:
        completed(TrainingService(repo, user_id="other"))
        service = TrainingService(repo)
        missing = all_analysis(repo, 7, include_periods=True)
        assert_confirmed(missing["strength_quality"], [], "not_imported")
        assert missing["week_report"]["card"]["facts"][0]["value"] is None
        assert missing["month_report"]["card"]["facts"][0]["value"] is None
        assert_confirmed(p1.strength_quality(repo), [], "not_imported")
        exercise = service.add_exercise(service.start_session("Warmup")["id"], "psa.ex.smith_incline_press", {
            "load_basis": "external_total_kg", "load_basis_confirmed": True})
        service.add_set(exercise["id"], {"set_type": "warmup", "completion_state": "completed", "reps": 8,
            "load_value": 20, "load_unit": "kg", "ended_at": datetime.now(timezone.utc).isoformat()})
        known = all_analysis(repo, 7)
        assert known["strength_quality"]["card"]["facts"][1]["value"] == 0
        assert known["strength_quality"]["sessions"][0]["volume_kg"] is None
        assert known["v13"]["metrics"]["STR-01"]["value"]["completed_work_parent_sets"] == 0


@pytest.mark.parametrize("has_dispute", [True, False])
def test_empty_or_excluded_history_is_not_reloaded_by_period_or_ordinary_view(tmp_path, monkeypatch, has_dispute):
    from healthzip.workflows import multi_period

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "periods.sqlite")) as repo:
        svc = TrainingService(repo)
        if has_dispute:
            row = completed(svc)
            svc.edit_set(row["set_uuid"], {"reps": 9}, base_revision=row["revision"])
            svc.delete_set(row["set_uuid"], base_revision=row["revision"])
        cutoff = datetime.now(timezone.utc) + timedelta(seconds=1)
        args = dict(window_start=(cutoff - timedelta(days=2)).isoformat(), window_end=cutoff.isoformat(),
                    cutoff_time=cutoff.isoformat())
        calls = []
        original = training_progress.strength_facts

        def count(*args, **kwargs):
            strength, changes = original(*args, **kwargs)
            calls.append(len(strength))
            return strength, changes

        monkeypatch.setattr(training_progress, "strength_facts", count)
        monkeypatch.setattr(multi_period, "strength_facts", count)
        ordinary = training_progress.build_training_longitudinal_profile(repo, **args)
        assert not calls
        periods = multi_period.build_multi_period(repo, {"timezone": "Asia/Shanghai", "cutoff_time": args["cutoff_time"]},
                                                   period="week", display_count=2)
        assert calls == [0]
        assert not periods["strength"]
        for fact in (ordinary, periods["training_longitudinal_profile"]):
            assert not fact["action_performance_profiles"]
            if has_dispute:
                assert any("record_conflicted" in r["reason_codes"] for r in fact["exclusions"]["performance"])


def test_invalid_request_does_not_poison_timezone_or_cache(tmp_path, monkeypatch):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from healthzip.analytics import v13
    from tests.integration.test_import_and_analysis import NOW, FrozenClock

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "zone.sqlite")) as repo:
        with pytest.raises(ZoneInfoNotFoundError):
            all_analysis(repo, 7, timezone_name="Not/A_Zone")
        with pytest.raises(ValueError):
            all_analysis(repo, "not-an-int")
        assert not repo.conn.in_transaction
        for module in (core, v13):
            monkeypatch.setattr(module, "datetime", FrozenClock)
        for name in ("Asia/Shanghai", "America/Los_Angeles", "Asia/Shanghai"):
            view = all_analysis(repo, 7, timezone_name=name, include_periods=True)
            day = datetime.fromisoformat(NOW).astimezone(ZoneInfo(name)).date()
            assert view["week_report"]["end"] == view["month_report"]["end"] == str(day)
            assert view["strength_quality"]["card"]["window"]["end"] == str(day)
