"""Synthetic measurements traversing the real import, publication and metric APIs."""

from contextlib import closing
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.body_metrics import VERSION, analyze_body_metric
from healthzip.analytics.v13 import analyze
from healthzip.analytics.workspaces import analyze_workspace
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.importers.incremental import import_json_payload
from healthzip.science.contracts import instant, validate_result
from healthzip.science.state import PHYSIOLOGY_VERSION
from tests.synthetic_arrival import publication_at

HRV = "HKQuantityTypeIdentifierHeartRateVariabilitySDNN"
STEPS = "HKQuantityTypeIdentifierStepCount"
UID = "8f864b07-f25d-41ab-bd1a-cc628a96aeba"
OTHER = "7065b513-a18c-4df2-bc8e-4b6bfa684143"
THIRD = "822fd68a-e529-4c7f-bb8f-300d39471312"
WINDOW = dict(
    window_start="2024-03-05T00:00:00+08:00",
    window_end="2024-03-06T00:00:00+08:00",
    cutoff_time="2030-01-01T00:00:00Z",
)
IDS = ["health_sample:1", "health_sample:2"]


@pytest.fixture
def repo(tmp_path):
    with closing(Repository(tmp_path / "metrics.db")) as db:
        yield db


def sample(uid, value, start, end, *, kind=HRV, device="Synthetic Watch"):
    return dict(
        type=kind, value=str(value), unit="count" if kind == STEPS else "ms",
        uuid=uid, sourceName="Synthetic", sourceVersion="1", device=device,
        startDate=f"2024-03-05 {start}:00 +0800", endDate=f"2024-03-05 {end}:00 +0800",
    )


def ingest(repo, *rows, entries=()):
    root = Element("HealthData")
    for i, row in enumerate(rows):
        node = SubElement(root, "Record", row)
        if not i:
            for key, value in entries:
                SubElement(node, "MetadataEntry", key=key, value=value)
    path = repo.path.parent / "export.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("export.xml", tostring(root))
    result = import_apple_zip(path, repo)
    assert result.status == "completed"
    return result


def verify(metric, options, ids, valid, version):
    validate_result(metric)
    assert metric["source_record_ids"] == ids
    assert (metric["valid_n"], metric["total_n"]) == (valid, len(ids))
    window = metric["window"]
    assert window["timezone"] == "Asia/Shanghai" and window["closure"] == "[start,end)"
    assert instant(window["start"]) == instant(options["window_start"])
    assert instant(window["end"]) == instant(options["window_end"])
    assert instant(metric["cutoff_time"]) == instant(options["cutoff_time"])
    assert metric["algorithm_version"] == version


def hrv(repo, **options):
    overview = analyze_workspace(repo, "心率", **options)["workspace_scope"]["metrics"]["STATE-SDNN"]
    detail = analyze_body_metric(repo, "hrv_sdnn_ms", **options)
    report = analyze(repo, **options)["metrics"]["STATE-SDNN"]
    return overview, detail, report


def points(metric):
    values = metric["value"] or {}
    if "streams" in values:
        return [p for s in values["streams"] for p in s["points"]]
    return [p for stream in values.values() for p in stream]


@pytest.mark.parametrize("mirror", ["reordered_zip", "json"])
def test_hrv_mirrors_preserve_two_observation_identities_and_three_receipts(repo, mirror):
    first = sample(UID, 30, "08:00", "08:01")
    second = sample(OTHER, 60, "09:00", "09:01")
    entries = [("HKMetadataKeySyncIdentifier", "origin"), ("HKMetadataKeySyncVersion", "1")]
    ingest(repo, first, second, entries=entries if mirror == "reordered_zip" else ())
    assert all(m["source_record_ids"] == IDS for m in hrv(repo, **WINDOW))
    if mirror == "reordered_zip":
        ingest(repo, first, second, entries=entries[::-1])
    else:
        receipt = import_json_payload({"samples": [first]}, repo, source_name="phone", source_ref="mirror")
        assert receipt.new == 1
    with closing(Repository(repo.path, read_only=True)) as db:
        revisions = dict(db.conn.execute(
            "SELECT record_id,revision_id FROM source_revision WHERE table_name='health_sample'"
        ))
        assert set(revisions) == {1, 2, 3}
        for i, metric in enumerate(hrv(db, **WINDOW)):
            point, = points(metric)
            assert (point["value"], point["n"], point["source_ids"]) == (45, 2, IDS)
            verify(metric, WINDOW, IDS, 2, VERSION if i == 1 else PHYSIOLOGY_VERSION)
            assert metric["data_status"] == ("partial" if i == 1 else "valid")
            assert metric["evidence_status"] == ("descriptive" if i == 1 else "observed")
            assert not metric["exclusions"] and not metric["coverage"]
            primary, independent = point["observations"]
            assert primary["source_revision_id"] == revisions[1]
            assert independent["source_revision_id"] == revisions[2]
            assert {e["source_revision_id"] for e in primary["sample_evidence"]} == {
                revisions[1], revisions[3]
            }
            assert {e["import_batch_id"] for e in primary["sample_evidence"]} == {1, 2}


def test_same_provider_uuid_on_different_devices_is_not_a_revision(repo):
    ingest(repo, sample(UID, 30, "08:00", "08:01"), sample(UID, 30, "08:00", "08:01", device="B"))
    for i, metric in enumerate(hrv(repo, **WINDOW)):
        verify(metric, WINDOW, IDS, 2, VERSION if i == 1 else PHYSIOLOGY_VERSION)
        assert sorted((p["n"], p["value"], p["source_ids"]) for p in points(metric)) == [
            (1, 30, [key]) for key in IDS
        ]


def test_midday_window_filters_each_hrv_before_daily_median(repo):
    ingest(repo, sample(UID, 30, "08:00", "08:01"), sample(OTHER, 60, "09:00", "09:01"),
           sample(THIRD, 90, "10:00", "10:01"))
    options = dict(WINDOW, window_start="2024-03-05T09:01:00+08:00", window_end="2024-03-05T10:01:00+08:00")
    for i, metric in enumerate(hrv(repo, **options)):
        point, = points(metric)
        assert (point["value"], point["n"], point["source_ids"]) == (60, 1, IDS[1:])
        verify(metric, options, IDS[1:], 1, VERSION if i == 1 else PHYSIOLOGY_VERSION)


def test_steps_exclude_only_overlapping_support(repo):
    ingest(repo, sample(UID, 100, "08:00", "08:20", kind=STEPS),
           sample(OTHER, 200, "08:10", "08:15", kind=STEPS),
           sample(THIRD, 500, "08:20", "08:30", kind=STEPS))
    metric = analyze_body_metric(repo, "steps", **WINDOW)
    point, = points(metric)
    assert (point["value"], point["n"], point["source_record_ids"]) == (500, 1, ["health_sample:3"])
    verify(metric, WINDOW, [*IDS, "health_sample:3"], 1, VERSION)
    assert {(e["id"], e["reason"]) for e in metric["exclusions"]} == {
        (key, "overlapping_support_unresolved") for key in IDS
    }


def test_vo2_correction_and_delete_preserve_only_the_issued_history(repo):
    def record(day, version):
        return {"samples": [dict(
            id="v1", type="vo2max", unit="mL/(kg·min)", value=40 + version,
            date=f"2024-03-{day:02}T11:00:00Z", sync_version=version,
        )]}

    def metric(day, cutoff, retrospective=False):
        return analyze(
            repo, window_start=f"2024-03-{day:02}T00:00:00Z",
            window_end=f"2024-03-{day+1:02}T00:00:00Z",
            cutoff_time=cutoff, retrospective=retrospective,
        )["observations"]["OBS-VO2-REPORTED"]

    first, correction, deleted = [f"2030-01-0{i}T00:00:00Z" for i in (1, 2, 3)]
    for at, payload in [(first, record(5, 1)), (correction, record(8, 2))]:
        with publication_at(at):
            assert import_json_payload(payload, repo, source_name="phone", source_ref="file").status == "completed"
    assert metric(5, correction)["value"] is None
    backfill = metric(8, first, True)
    assert backfill["value"]["streams"][0]["observations"][0]["value"] == 42
    assert "retrospective_snapshot_not_prospective" in backfill["reason_codes"]
    with publication_at(deleted):
        import_json_payload({"deleted": [{"id": "v1", "sync_version": 3}]},
                            repo, source_name="phone", source_ref="file")
    for day, at, expected in [(5, first, 41), (8, correction, 42)]:
        previous = metric(day, at)
        assert previous["value"]["streams"][0]["observations"][0]["value"] == expected
        assert previous["valid_n"] == previous["total_n"] == 1
        assert previous["coverage"][0]["numerator"] == previous["coverage"][0]["denominator"] == 1
        for mode in (False, True):
            empty = metric(day, deleted, mode)
            assert empty["value"] is None and empty["source_record_ids"] == []
            assert empty["data_status"] == "insufficient" and empty["valid_n"] == empty["total_n"] == 0


@pytest.mark.parametrize("interval", [True, False])
def test_step_mirrors_contribute_once_with_original_measurement_ids(repo, interval):
    if interval:
        first = sample(UID, 1000, "08:00", "08:10", kind=STEPS)
        ingest(repo, first, sample(OTHER, 500, "09:00", "09:10", kind=STEPS))
        import_json_payload({"samples": [first]}, repo, source_name="phone")
        expected, ids = 1500, IDS
    else:
        first = sample(UID, 100, "08:00", "08:00", kind=STEPS)
        entries = [("HKMetadataKeySyncIdentifier", "origin"), ("HKMetadataKeySyncVersion", "1")]
        ingest(repo, first, entries=entries)
        ingest(repo, first, entries=entries[::-1])
        expected, ids = 100, IDS[:1]
    metric = analyze_body_metric(repo, "steps", **WINDOW)
    verify(metric, WINDOW, ids, len(ids), VERSION)
    point, = points(metric)
    assert (point["value"], point["n"], point["source_record_ids"]) == (expected, len(ids), ids)
    assert not metric["exclusions"]
    assert [e["id"] for e in point["observations"][0]["sample_evidence"]] == [1, len(ids)+1]


def test_step_history_changes_only_the_identified_source(repo):
    first = sample(UID, 100, "08:00", "08:00", kind=STEPS)
    entries = [("HKMetadataKeySyncIdentifier", "origin"), ("HKMetadataKeySyncVersion", "1")]
    ingest(repo, first, dict(first, sourceName="Independent"), entries=entries)
    cutoffs = []
    for payload in ({"samples": [dict(first, sync_version=1)]},
                    {"samples": [dict(first, sync_version=2, value=110)]},
                    {"deleted": [{"id": UID, "sync_version": 3}]}):
        assert import_json_payload(payload, repo, source_name="phone").status == "completed"
        cutoffs.append(repo.one("SELECT max(published_at) FROM fact_publication")[0])
    with closing(Repository(repo.path, read_only=True)) as db:
        for cutoff, expected, ids in zip(cutoffs, [100, 110, None], [IDS[:1], ["health_sample:4"], []]):
            options = dict(WINDOW, cutoff_time=cutoff)
            own = analyze_body_metric(db, "steps", source_filter=["Synthetic"], **options)
            verify(own, options, ids, len(ids), VERSION)
            assert [(p["value"], p["n"]) for p in points(own)] == ([] if expected is None else [(expected, 1)])
            independent = analyze_body_metric(db, "steps", source_filter=["Independent"], **options)
            verify(independent, options, IDS[1:], 1, VERSION)
            assert [(p["value"], p["n"]) for p in points(independent)] == [(100, 1)]


@pytest.mark.parametrize("kind", [STEPS, HRV])
def test_conflicting_candidates_are_explained_without_removing_the_healthy_record(repo, kind):
    first = sample(UID, 100, "08:00", "08:00", kind=kind)
    ingest(repo, first, sample(OTHER, 60, "09:00", "09:00", kind=kind), entries=[
        ("HKMetadataKeySyncIdentifier", "origin"), ("HKMetadataKeySyncVersion", "1")
    ])
    import_json_payload({"samples": [dict(first, value=101, sync_version=1)]}, repo, source_name="phone")
    metrics = hrv(repo, **WINDOW) if kind == HRV else [analyze_body_metric(repo, "steps", **WINDOW)]
    for metric in metrics:
        assert metric["source_record_ids"] == IDS[1:]
        assert metric["valid_n"] == metric["total_n"] == 1
        assert [(p["value"], p["n"]) for p in points(metric)] == [(60, 1)]
        assert {(e["id"], e["reason"]) for e in metric["exclusions"]} == {
            ("health_sample:1", "sample_identity_conflict"), ("health_sample:3", "sample_identity_conflict")
        }
        assert all(e["source_revision_id"] and e["import_batch_id"] for e in metric["exclusions"])


def test_mirror_does_not_revoke_a_declared_night(repo):
    from healthzip.analytics.sleep_selection import (
        declare_episode,
        selected_sleep_metrics,
        sleep_options,
    )
    from healthzip.analytics.v13 import snapshot
    from healthzip.science.contracts import Window, canonical_hash, select_as_of

    row = sample(UID, "HKCategoryValueSleepAnalysisAsleepCore", "00:00", "07:00",
                 kind="HKCategoryTypeIdentifierSleepAnalysis")
    del row["unit"]
    entries = [("HKMetadataKeySyncIdentifier", "night"), ("HKMetadataKeySyncVersion", "1")]
    ingest(repo, row, entries=entries)
    window = Window(*WINDOW.values(), "Asia/Shanghai")
    records, _ = snapshot(repo, WINDOW["cutoff_time"], include_training=False)
    options = sleep_options(records, window)
    stream, = options["streams"]
    observation, = stream["observations"]
    original, = select_as_of(records, window, overlap=True)[0]
    legacy = {k: v for k, v in original.items() if k not in {"resolved_measurement_id", "source_revision_id"}}
    assert observation["revision_sha256"] == canonical_hash(legacy)
    night = declare_episode(options, stream["stream_id"], start=observation["start"], end=observation["end"],
                            attribution_date="2024-03-05", declared_at=WINDOW["cutoff_time"])
    ingest(repo, row, entries=entries[::-1])
    records, _ = snapshot(repo, WINDOW["cutoff_time"], include_training=False)
    metrics, audit = selected_sleep_metrics(records, window, {
        "stream_id": stream["stream_id"], "episodes": [night], "main_episode_id": night["id"],
    })
    assert audit["accepted"]
    assert metrics["STATE-SLEEP-MAIN"]["value"]["observed_minutes"] == 420
    assert metrics["STATE-SLEEP-MAIN"]["source_record_ids"] == IDS[:1]


def test_hrv_observation_dates_are_independent_of_import_order(repo):
    ingest(repo, sample(OTHER, 60, "09:00", "09:01"), sample(UID, 30, "08:00", "08:01"))
    for metric in hrv(repo, **WINDOW):
        point, = points(metric)
        assert point["source_ids"] == IDS[::-1]
        assert [obs["value"] for obs in point["observations"]] == [30, 60]


def test_calendar_and_monthly_record_the_same_conflicting_hrv_candidates(repo):
    from healthzip.analytics.workspace_summary import workspace_summary
    from healthzip.workflows.multi_period import build_multi_period
    from tests.synthetic_arrival import fixture_sql

    first = sample(UID, 100, "08:00", "08:00")
    ingest(repo, first, sample(OTHER, 60, "09:00", "09:00"), entries=[
        ("HKMetadataKeySyncIdentifier", "origin"), ("HKMetadataKeySyncVersion", "1")
    ])
    import_json_payload({"samples": [dict(first, value=101, sync_version=1)]}, repo, source_name="phone")
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2024-03-05T14:00:00Z'")
    repo.conn.commit()
    cutoff = "2024-03-06T00:00:00+08:00"
    period, = workspace_summary(repo, "心率", cutoff_time=cutoff, period="week")["periods"]
    metric = period["metrics"]["STATE-SDNN"]
    assert metric["source_record_ids"] == IDS[1:]
    report = build_multi_period(repo, {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"},
                                period="month", display_count=2, knowledge_root=repo.path.parent / "knowledge")
    assert [r["id"] for r in report["raw_body_records"]] == IDS[1:]
    for exclusions in (metric["exclusions"], report["coverage"]["excluded_body_records"]):
        assert {(e["id"], e["reason"]) for e in exclusions} == {
            ("health_sample:1", "sample_identity_conflict"), ("health_sample:3", "sample_identity_conflict")
        }


def test_workout_heart_rate_uses_half_open_support_and_keeps_ordinary_samples(repo):
    from healthzip.analytics.workouts import calendar_workouts

    root = Element("HealthData")
    SubElement(root, "Workout", workoutActivityType="HKWorkoutActivityTypeRunning",
               sourceName="Synthetic", device="Synthetic Watch", duration="10", durationUnit="min",
               startDate="2024-03-05 08:00:00 +0800", endDate="2024-03-05 08:10:00 +0800")
    for uid, stamp, rate in [(UID, "08:00", 110), (OTHER, "08:09", 130), (THIRD, "08:10", 100)]:
        item = sample(uid, rate, stamp, stamp, kind="HKQuantityTypeIdentifierHeartRate")
        SubElement(root, "Record", dict(item, unit="count/min"))
    path = repo.path.parent / "run.zip"
    with ZipFile(path, "w") as output:
        output.writestr("export.xml", tostring(root))
    assert import_apple_zip(path, repo).records_inserted == 4
    workout, = calendar_workouts(repo, **WINDOW)
    assert workout["record_id"] == "workout:1" and workout["duration_seconds"] == 600
    heart = analyze_body_metric(repo, "workout_heart_rate_bpm", **WINDOW)
    verify(heart, WINDOW, IDS, 2, VERSION)
    assert [p["value"] for p in points(heart)] == [110, 130]
    assert all(p["observations"][0]["workout_ids"] == ["workout:1"] for p in points(heart))
    ordinary = analyze_body_metric(repo, "heart_rate_bpm", **WINDOW)
    verify(ordinary, WINDOW, [*IDS, "health_sample:3"], 3, VERSION)


@pytest.mark.parametrize("kind, metric", [
    ("HKQuantityTypeIdentifierHeartRate", "heart_rate_bpm"),
    (HRV, "hrv_sdnn_ms"),
])
def test_body_fact_id_binds_each_input_once_across_overlapping_periods(repo, kind, metric):
    from healthzip.science.contracts import canonical_hash

    unit = "count/min" if metric == "heart_rate_bpm" else "ms"
    first = dict(sample(UID, 50, "08:00", "08:01", kind=kind), unit=unit)
    earlier = dict(sample(OTHER, 60, "09:00", "09:01", kind=kind), unit=unit,
                   startDate="2024-03-04 09:00:00 +0800", endDate="2024-03-04 09:01:00 +0800")
    ingest(repo, first, earlier)
    detail = analyze_body_metric(repo, metric, **WINDOW)
    stream, = detail["value"]["streams"]
    identity = [stream[k] for k in ("source", "device", "protocol", "source_version")]
    facts = [("2024-03-04", 60.0, [IDS[1]]), ("2024-03-05", 50.0, [IDS[0]])]
    assert stream["fact_id"] == "body:" + canonical_hash([detail["scope"], identity, facts])


def test_estimate_evidence_is_independent_of_other_questions(repo):
    from healthzip.analytics.body_metrics import analyze_questions
    from tests.integration.test_followup_action_observation_units import (
        END,
        SELECTED,
        START,
        STOP,
        estimate,
    )

    estimate(repo, 6, "2026-09-06T09:00:00Z", 420)
    estimate(repo, 7, "2026-09-16T09:00:00Z", 445)
    args = dict(window_start=SELECTED, window_end=STOP, cutoff_time=STOP,
                timezone_name="UTC", previous={"start": START, "end": END})
    with closing(Repository(repo.path, read_only=True)) as db:
        revisions = dict(db.conn.execute(
            "SELECT record_id,revision_id FROM source_revision WHERE table_name='health_sample'"
        ))
        metric = "six_minute_walk_m"
        stream, = analyze_body_metric(db, metric, **args)["value"]["streams"]
        for ids in (["W7"], ["W4", "W7"]):
            questions = analyze_questions(db, question_ids=ids, **args)
            question = next(q for q in questions if q["id"] == "W7")
            row = next(r for r in question["rows"] if r.get("metric") == metric)
            for period, identity in (("current", 7), ("previous", 6)):
                summary = row["comparison"][period]
                assert summary == stream[period]
                point, = summary["estimate_observations"]
                original, = point["observations"]
                assert original["source_revision_id"] == revisions[identity]


def test_action_conditions_identify_the_visible_source_revision(repo):
    from healthzip.workflows.actions import followup
    from tests.integration.test_action_outcome_repairs import STOP, baseline, choose, sample

    for i, day in enumerate((1, 2, 10, 11), 5):
        sample(repo, i, day, 30 + i, metric="hrv_sdnn_ms")
    action = choose(repo, baseline(repo, qid="W6"))
    sample(repo, 7, 10, 45, metric="hrv_sdnn_ms", posture="standing", available="2026-08-16T08:00:00Z")
    with closing(Repository(repo.path, read_only=True)) as db:
        rows = db.rows("SELECT record_id,revision_id FROM source_revision "
                       "WHERE table_name='health_sample' ORDER BY revision_id")
        assert [r[0] for r in rows] == [5, 6, 7, 8, 7]
        for cutoff, index in ((STOP, 2), ("2026-08-17T08:00:00Z", 4), (STOP, 2)):
            review = followup(db, action, cutoff_time=cutoff)["review"]
            groups = review["primary_observations"]
            # Only the later revision declares a posture, creating a distinct condition.
            assert len(groups) == (2 if index == 4 else 1)
            assert all(group["type"] == "measurement_conditions" for group in groups)
            records = [r for group in groups for r in group["current"]["records"]]
            assert len(records) == 2
            assert sum(r["posture"] == "standing" for r in records) == (index == 4)
            assert {r["id"]: r["source_revision_id"] for r in records} == {
                "health_sample:7": rows[index][1], "health_sample:8": rows[3][1]
            }


@pytest.mark.parametrize("metric,kind,question", [
    ("hrv_sdnn_ms", HRV, "W6"),
    ("hrv_sdnn_ms", HRV, "W2"),
    ("steps", STEPS, "W7"),
])
def test_questions_and_detail_split_a_local_day_before_aggregation(repo, metric, kind, question):
    from healthzip.analytics.body_metrics import analyze_questions

    ingest(repo, sample(UID, 30, "08:00", "08:01", kind=kind),
           sample(OTHER, 60, "10:00", "10:01", kind=kind))
    args = dict(WINDOW, window_start="2024-03-05T09:00:00+08:00",
                window_end="2024-03-05T12:00:00+08:00", timezone_name="Asia/Shanghai")
    with closing(Repository(repo.path, read_only=True)) as db:
        stream, = analyze_body_metric(db, metric, **args)["value"]["streams"]
        view, = analyze_questions(db, question_ids=[question], **args)
        row, = [r for r in view["rows"] if r.get("metric") == metric]
        for period, value, identity in (("previous", 30, IDS[0]), ("current", 60, IDS[1])):
            point, = stream[period]["partial_daily_points"]
            assert (point["value"], point["n"], point["source_ids"]) == (value, 1, [identity])
            assert row["comparison"][period] == stream[period]


def test_weekly_report_clips_previous_hrv_before_the_daily_median(repo):
    from unittest.mock import patch

    from healthzip.workflows.period_report import create_report, load_report
    from healthzip.workflows.report_objects import read_multi_period, read_question
    from tests.core_rewrite.compare_programs import Clock

    class Arrival(Clock):
        point = instant("2024-03-12T08:30:00+08:00")

    today = dict(sample(THIRD, 70, "08:00", "08:01"),
                 startDate="2024-03-12 08:00:00 +0800", endDate="2024-03-12 08:01:00 +0800")
    with closing(Repository(repo.path)) as writer, publication_at(Arrival.point.isoformat()), \
            patch("healthzip.db.repository.datetime", Arrival), patch("datetime.datetime", Arrival):
        writer.conn.create_function("strftime", 2, Arrival.sqlite)
        ingest(writer, sample(UID, 30, "08:00", "08:01"), sample(OTHER, 60, "10:00", "10:01"), today)
    cutoff = "2024-03-12T09:00:00+08:00"
    report = create_report(repo, {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"},
                           period="week", display_count=2, knowledge_root=repo.path.parent / "knowledge")
    issued = read_multi_period(repo, report)
    with closing(Repository(repo.path, read_only=True)) as db:
        reopened = load_report(db, report["report_id"])
        frozen = read_multi_period(db, reopened)
        assert frozen == issued
        assert frozen["body_source_revisions"] == {
            f"health_sample:{rid}": rev for rid, rev in db.rows(
                "SELECT record_id,revision_id FROM source_revision WHERE table_name='health_sample'"
            )
        }
        series, = [s for s in frozen["body"] if s["metric"] == "hrv_sdnn_ms"]
        prior, current = series["periods"]
        full_day = {"date": "2024-03-05", "value": 45, "n": 2, "source_ids": IDS}
        earlier = {"date": "2024-03-05", "value": 30, "n": 1, "source_ids": IDS[:1]}
        latest = {"date": "2024-03-12", "value": 70, "n": 1, "source_ids": ["health_sample:3"]}
        assert prior["daily_points"] == [full_day]
        assert current["partial_daily_points"] == [latest]
        for qid in ("W2", "W6"):
            ref, = [q for q in reopened["questions"] if q["id"] == qid]
            view = read_question(db, ref)
            row, = [r for r in view["rows"] if r.get("metric") == "hrv_sdnn_ms"]
            for name, period, stop, expected in (
                ("previous", prior, "2024-03-05T09:00:00+08:00", earlier),
                ("current", current, cutoff, latest),
            ):
                fair = period["fair"]
                question = row["comparison"][name]
                assert instant(question["window"]["end"]) == instant(fair["window"]["end"]) == instant(stop)
                assert question["partial_daily_points"] == [expected]
                assert fair["partial_daily_points"] == [expected]
                assert fair["daily_points"] == question["daily_points"] == []
