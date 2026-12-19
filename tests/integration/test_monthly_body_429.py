"""Independent body controls through public imports, training events and issued reports."""

from contextlib import closing
from datetime import datetime

import pytest

from artifacts.decision_425.periods import build as f
from healthzip.workflows.period_report import create_report
from tests.integration.test_monthly_combined_evidence import mixed_input
from tests.sleep_strength_fixture import import_sleep


@pytest.fixture
def replay(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def run(*, values=(11, 10, 9, 8), nights=(476, 443, 408, 377), availability=None,
            opposing=False, rest=False, load=False, no_start=False, split_dates=False):
        original = f.TrainingService.edit_set

        def write(service, uid, fields, **options):
            data = fields.copy()
            if no_start:
                data.pop("started_at")
            if rest:
                stamp = datetime.fromisoformat(data["ended_at"])
                if stamp.minute > 5:
                    data.update(rest_recorded_s=201 - (stamp.day - 2) * 4, rest_recorded_method="manual")
            return original(service, uid, data, **options)

        monkeypatch.setattr(f.TrainingService, "edit_set", write)
        rows = []
        with closing(f.Repository(tmp_path / "body.sqlite3")) as repo:
            for i, (day, n, minutes) in enumerate(zip((2, 9, 16, 23), values, nights, strict=True)):
                start = datetime.fromisoformat(f"2026-11-{day:02}T17:00:00+08:00")
                if minutes is not None:
                    import_sleep(repo, start, minutes, available_at=availability)
                entries = [(f.B, [n] * 3)]
                if opposing:
                    entries.append((f.I, [7 + i] * 3))
                rows.append(dict(day=day, hour=17, entries=entries, load=57 + i if load else 57))
                if split_dates:
                    rows.append(dict(day=day + 1, hour=17, entries=[(f.I, [7 + i] * 3)], sleep=minutes))
            ids = f.make(repo, rows)
            report, summary = f.issue(repo, f.MONTH_CUTOFF)
            metric = f.read_multi_period(repo, report, fields=("sleep_strength",))["sleep_strength"]
            assert report["markdown"] == f.load_report(repo, report["report_id"])["markdown"]
            assert summary["brief"]["body"] in report["markdown"]
            assert set(ids) == set(summary["graph"]["marks"])
            return summary, report["markdown"], metric

    return run


def test_batch_arrival_never_inflates_personal_baseline_or_strict_comparisons(replay):
    summary, markdown, metric = replay(availability="2026-11-28T22:50:00+08:00")
    groups = metric["value"]["groups"]
    assert all(not row["reference"]["recorded_days"] for g in groups for row in g["rows"])
    assert not any(g["support"] or g["counterexamples"] or g["adjacent_changes"] for g in groups)
    assert summary["coverage"]["distinct_main_sleep_nights"] == 0
    assert all(p["late_body"][0]["record_refs"] for p in summary["records"])
    assert not summary["graph"]["sleep"]
    assert all(not r["pairs"] for s in summary["graph"]["scopes"] for r in s["rows"])
    review = summary["body_review"]["retrospective"]
    assert len(review) == 4 and [r["minutes"] for r in review] == [476, 443, 408, 377]
    assert {ref for item in review for ref in item["refs"]} == set(summary["graph"]["marks"])
    for r in review:
        assert r["record_refs"] and r["revisions"] and len(r["refs"]) == 3
        assert all(summary["graph"]["marks"][ref]["review_night"]["reading"] == r["reading"]
                   for ref in r["refs"])
        assert r["reading"] in markdown and r["revisions"][0]["revision_sha256"] in markdown
        assert r["available_at"] == "2026-11-28T22:50:00+08:00"
    assert "4 晚" in summary["brief"]["body"] and "仅供回看" in summary["brief"]["body"]


def test_cutoff_excludes_later_inputs_from_all_reading_layers(replay):
    s, md, metric = replay(availability="2026-12-04T01:00:00+08:00")
    assert not metric["value"]["sleep_episodes"]
    assert not s["body_review"]["retrospective"] and not s["graph"]["sleep"]
    assert "合成主睡眠手表" not in md and "2026-12-04T01:00" not in str(s)


@pytest.mark.parametrize(("kwargs", "expected"), [
    ({}, ("4 场", "4 晚", "3 次共同", "不能")),
    (dict(nights=(476, 415, 476, 476)), ("1 次共同", "2 次反例", "415→476", "仍")),
    (dict(values=(11, 10, 9, 12)), ("2 次共同", "1 次反例", "408→377", "9→12")),
    (dict(values=(11, 11, 11, 11)), ("3 次反例", "11", "持平")),
    (dict(values=(8, 9, 10, 11)), ("3 次反例", "8→11", "增加")),
    (dict(nights=(476, 443, 408, None)), ("3 次回落", "只有 2 次", "最近 1 次缺少")),
    (dict(opposing=True), ("上斜哑铃卧推", "平板卧推", "11→8", "7→10", "全身")),
    (dict(no_start=True), ("组开始", "组前", "4 晚", "0 次")),
    (dict(load=True), ("同重", "4 晚", "0 次")),
    (dict(rest=True), ("第 2、3 组", "201→173→145→117", "实际休息")),
])
def test_denominator_exception_and_condition_are_readable_on_the_signed_brief(replay, kwargs, expected):
    s, _, _ = replay(**kwargs)
    text = s["brief"]["body"]
    assert all(word in text for word in expected), text
    assert "缺少同来源" not in text
    if kwargs.get("no_start") or kwargs.get("load"):
        assert all(not r["pairs"] for scope in s["graph"]["scopes"] for r in scope["rows"])
    else:
        assert "9 次共同" not in text
    if kwargs.get("rest"):
        assert "第 1 组实际休息" not in text
        assert "手记" in text
    if kwargs.get("values") == (11, 11, 11, 11):
        assert all("反例" in item["note"] for row in s["graph"]["scopes"][0]["rows"]
                   for item in row["evidence"] if item["metric"] == "main_sleep_minutes")
    if kwargs.get("no_start"):
        assert "开始本组" in s["brief"]["action"]
    if kwargs.get("opposing"):
        linked = {s["graph"]["marks"][ref]["exercise_id"] for i in s["brief_links"]["body"]
                  for ref in s["evidence"][i]["refs"]}
        assert linked == {f.B, f.I}
    assert s["graph"]["scopes"][0]["guide"]["sleep"] == text


def test_parallel_movements_on_different_dates_do_not_share_an_exposure(replay):
    s, _, _ = replay(split_dates=True)
    assert "上斜哑铃卧推" not in s["brief"]["body"]
    assert s["coverage"]["distinct_main_sleep_nights"] == 8


@pytest.mark.parametrize(("case", "reason"), [
    ("changed", "来源变化"), ("no_protocol", "协议未确认"), ("late", "训练后才到达"),
    ("missing", "缺少睡眠"), ("aligned", "静息心率升高"), ("opposed", "不一致"),
])
def test_mixed_signal_reading_preserves_each_source_boundary(tmp_path, case, reason):
    with closing(f.Repository(tmp_path / "mixed.db")) as repo:
        report = create_report(repo, mixed_input(repo, case), period="month", report_month="2026-11",
                               knowledge_root=tmp_path / "empty")
        text = report["multi_period"]["observation_summary"]["brief"]["body"]
    assert reason in text and ("睡眠缩短" in text or case == "missing")
    assert "量表未确认" in text and "疲劳为 3" in text
    assert text in report["markdown"]
    if case == "late":
        marks = report["multi_period"]["observation_summary"]["graph"]["marks"]
        latest = next(p for p in marks.values() if p["date"] == "2026-11-25")
        assert not any(o["metric"] == "resting_heart_rate_bpm" for o in latest["observations"])
        assert "70 bpm" in latest["late_observations"][0]
        assert latest["late_observations"][0] in report["markdown"]


@pytest.mark.parametrize(("clock", "reason"), [
    (None, "未确认主睡眠"),
    ("2026-11-17T17:29:00+08:00", "训练前确认"),
    ("2026-11-17T18:10:00+08:00", "事后确认"),
])
def test_standard_zip_without_explicit_completeness_never_becomes_a_full_night(tmp_path, clock, reason):
    from tests.final_sleep_zip_fixture import AFTER, ZONE, declaration_app, save_night
    from tests.integration.test_final_sleep_zip import populated

    repo, source, _ = populated(tmp_path)
    path = repo.path
    repo.close()
    if clock:
        save_night(declaration_app(path, clock=clock), source)
    with closing(f.Repository(path)) as db:
        report = create_report(db, dict(cutoff_time=AFTER, timezone=ZONE), period="month",
                               knowledge_root=tmp_path / "empty")
        summary = report["multi_period"]["observation_summary"]
    assert not summary["graph"]["sleep"] and summary["coverage"]["distinct_main_sleep_nights"] == 0
    assert reason in summary["brief"]["body"]
    if clock:
        assert "420 分钟" in summary["brief"]["body"] and "整夜时长未知" in summary["brief"]["body"]
        assert clock in str(summary["graph"]["marks"])


def test_late_sleep_cannot_become_evidence_for_a_reference_set_decline(tmp_path):
    from tests.f1_sleep_review_fixture import CUTOFF, ZONE, seed_f1_sleep

    with closing(f.Repository(tmp_path / "decline.db")) as repo:
        seed_f1_sleep(repo, late_day=19)
        import_sleep(repo, datetime.fromisoformat("2026-11-19T00:00:00+08:00"), 310,
                     available_at="2026-11-22T12:00:00+08:00")
        rpt = create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE}, period="month",
                            knowledge_root=tmp_path / "empty", include_details=True)
        multi = rpt["multi_period"]
    fact = next(item for item in multi["training_longitudinal_profile"]["body_training_associations"]
                if item["relationship_id"] == "sleep_before_strength")
    late, = [p for series in fact["series"] for p in series["pairs"] if not p["available_before_outcome"]]
    assert not late["comparison_support"] and late["exposure"]["value"] == 310
    assert "仅供回看" in " ".join(multi["training_report_summary"]["explanations"])


def test_unknown_duration_protocol_is_not_an_execution_restriction():
    from healthzip.analytics.report_observations import change_reading, describe_case
    from tests.unit.test_report_observations import rows

    pts = rows([35, 45])
    for point in pts:
        point.update(unit="s", comparison_eligible=False,
                     limitations=["outcome_series_condition_or_protocol_unknown"])
    facts, _ = describe_case(pts, [], {"kind": "month"})
    line = change_reading(facts[0])
    assert "45 秒" in line and "协议待确认" in line and "执行条件、质量" not in line


@pytest.mark.parametrize("fault", ["revision", "device"])
def test_shared_pair_requires_same_source_revision_and_known_device(fault):
    from healthzip.analytics.cross_target_report import cross_target_review
    from tests.unit.test_cross_target_report_provenance import joint_cases

    cases = joint_cases()
    for i, case in enumerate(cases):
        pair = case["descriptive_facts"][0]["body"]["physiology"][0]["support"][0]
        pair["body_revisions"] = [[1], [2 + i if fault == "revision" else 2]]
        if fault == "device":
            pair["source_protocol"] = ("watch", None, "morning", "1")
    assert not cross_target_review(cases)["pairs"]


def test_body_comparison_includes_the_opposing_task_on_identical_heart_samples(tmp_path):
    from tests.integration.test_monthly_multibody_scope import _seed

    with closing(f.Repository(tmp_path / "pulse.db")) as repo:
        spec = _seed(repo, "divergent_target")
        report = create_report(repo, spec["analysis"], period="month", report_month="2026-11",
                               knowledge_root=tmp_path / "empty")
        s = report["multi_period"]["observation_summary"]
    text = s["brief"]["body"]
    assert not s["overall_review"]["pairs"]
    assert all(label in text for label in ("卧推", "高位下拉", "68→70 bpm", "10→8", "11→12")), text
    assert s["brief_links"]["body"]


def test_incomplete_week_overnight_and_repeated_sessions_preserve_exposure_identity(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "replay.db")) as repo:
        arrival = "2026-11-28T22:50:00+08:00"
        for day, options in [(7, {}), (10, dict(classification="nap")), (11, {})]:
            import_sleep(repo, datetime.fromisoformat(f"2026-11-{day:02}T00:00:00+08:00"),
                         433, available_at=arrival, **options)
        f.make(repo, [dict(day=d, hour=h, entries=[(f.B, [9])])
                      for d, h in [(7, 17), (8, 0), (10, 16), (11, 1)]])
        _, s = f.issue(repo, f.MONTH_CUTOFF)
    review = s["body_review"]
    assert review["retrospective_nights"] == 1
    sessions = review["retrospective"]
    assert len(sessions) == 2 and len({x["episode_id"] for x in sessions}) == 1
    assert all(x["date"] == "2026-11-07" for x in sessions)
    assert all(not x["paired"] for x in review["series"])
    assert "2026-11-08" in "".join(s["body"]) and "2026-11-07" in "".join(s["body"])


def test_same_wake_date_across_devices_is_a_single_night_without_a_unique_exposure(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "dual.db")) as repo:
        for day in (2, 9):
            clock = datetime.fromisoformat(f"2026-11-{day:02}T17:00:00+08:00")
            import_sleep(repo, clock, 460 - day)
            import_sleep(repo, clock, 449 - day, namespace="second-export", source="second", device="backup")
        f.make(repo, [dict(day=d, hour=17, entries=[(f.B, [10 - i])]) for i, d in enumerate((2, 9))])
        _, s = f.issue(repo, f.MONTH_CUTOFF)
    assert s["coverage"]["distinct_main_sleep_nights"] == 2
    assert all(len(row["sleep"]) == 2 for row in s["records"])
    assert not any(r["paired"] for r in s["body_review"]["series"])
    assert "2 晚" in s["brief"]["body"] and "唯一配对" in s["brief"]["body"]


def test_no_sleep_pair_in_one_load_does_not_erase_another_load_comparison(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "loads.db")) as repo:
        f.make(repo, [dict(day=d, hour=17, entries=[(f.B, [n])], load=w, sleep=m)
                      for d, n, w, m in [(2, 10, 57, 470), (9, 9, 57, None), (16, 8, 61, 445), (23, 9, 61, 440)]])
        _, s = f.issue(repo, f.MONTH_CUTOFF)
    assert sorted(r["paired"] for r in s["body_review"]["series"]) == [0, 1]
    text = s["brief"]["body"]
    assert "57 kg" in text and "2 场" in text and "换重后缺少" not in text, text
