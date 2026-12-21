"""A correction can move an Apple Workout's endpoints, including across month boundaries."""
import json
from contextlib import closing
from datetime import date, datetime, timedelta
from itertools import permutations
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.workouts import (
    build_activity_profiles,
    calendar_workouts,
    summarize_workouts,
    workout_inventory,
)
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers.apple_xml import import_apple_zip

NOW = "2099-01-01T00:00:00Z"
DAY = "2025-03-31"
WINDOW = dict(window_start="2025-03-01T00:00:00+08:00", window_end="2025-04-02T00:00:00+08:00",
              cutoff_time=NOW)


def upload(repo, version, minutes, energy, *, source="Runner", key="stable", start="23:15", uuid=None, heart=None, device="watch"):
    tree = Element("HealthData")
    SubElement(tree, "ExportDate", value=str(repo.one("SELECT count(*) FROM import_batch")[0] + 1))
    first = datetime.fromisoformat(f"{DAY}T{start}:00+08:00")
    last = first + timedelta(minutes=minutes)
    dates = dict(startDate=first.strftime("%Y-%m-%d %H:%M:%S %z"),
                 endDate=last.strftime("%Y-%m-%d %H:%M:%S %z"))
    workout = SubElement(tree, "Workout", workoutActivityType="HKWorkoutActivityTypeRunning",
                         device="watch", sourceName=source, totalDistance="5", totalDistanceUnit="km",
                         duration=str(minutes), durationUnit="min", totalEnergyBurned=str(energy),
                         totalEnergyBurnedUnit="kcal", **dates)
    if not device:
        workout.attrib.pop("device")
    else:
        workout.set("device", device)
    if uuid:
        workout.set("uuid", uuid)
    if key:
        SubElement(workout, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value=key)
    if version is not None:
        SubElement(workout, "MetadataEntry", key="HKMetadataKeySyncVersion", value=str(version))
    SubElement(workout, "WorkoutStatistics", type="HKQuantityTypeIdentifierActiveEnergyBurned",
               sum=str(energy - 5), unit="kcal", **dates)
    if heart:
        SubElement(workout, "WorkoutStatistics", type="HKQuantityTypeIdentifierHeartRate",
                   unit="count/min", average=str(heart), **dates)
    SubElement(workout, "WorkoutEvent", date=dates["endDate"], type="stop")
    archive = repo.path.with_suffix(".zip")
    with ZipFile(archive, "w") as output:
        output.writestr("apple_health_export/export.xml", tostring(tree))
    receipt = import_apple_zip(archive, repo)
    print(json.dumps(dict(xml=tostring(tree).decode(), result=receipt.as_dict())))
    assert receipt.status == "completed"
    return receipt


def totals(repo):
    inventory = workout_inventory(repo)["rows"]
    result = summarize_workouts(inventory, "month", date(2025, 3, 1), date(2025, 3, 31))["totals"]
    print(json.dumps(result))
    return result


@pytest.mark.parametrize("reverse", [False, True])
def test_time_correction_and_linked_measurements_survive_replays(tmp_path, reverse):
    db = tmp_path / "workout.db"
    old, latest = (1, 50, 450), (2, 40, 350)
    order = [latest, old] if reverse else [old, latest]
    for n, sample in enumerate(order + [old, latest]):
        with closing(Repository(db)) as repo:
            upload(repo, *sample)
            if n == 0:
                stamp = repo.one("SELECT max(published_at) FROM fact_publication")[0]
            amount = old if n == 0 and not reverse else latest
            result = totals(repo)
            assert (result["workout_count"], result["duration_seconds"], result["energy_kcal"]) == (
                1, 60 * amount[1], amount[2])
            cal, = calendar_workouts(repo, **WINDOW)
            assert cal["duration_seconds"] == 60 * amount[1] and not cal.get("count_exclusion_reason")
            assert build_activity_profiles(repo, **WINDOW)["coverage"] == {
                "eligible_workouts": 1, "excluded_workouts": 0}
            assert [s["sum_value"] for s in samples_as_of(repo, NOW, "workout_statistic")] == [amount[2] - 5]
            assert len(samples_as_of(repo, NOW, "workout_event")) == 1
            assert samples_as_of(repo, stamp, "workout")[0]["energy_value"] == order[0][2]
    with closing(Repository(db)) as repo:
        for table in ("workout", "workout_event", "workout_statistic"):
            assert repo.one(f"SELECT count(*) FROM {table}")[0] == 2
            assert repo.one(f"SELECT count(*) FROM {table} WHERE record_status='superseded'")[0] == 1
        assert [tuple(r) for r in repo.rows("SELECT duration_seconds,energy_value FROM workout ORDER BY 1")] == [
            (2400, 350), (3000, 450)]
        from healthzip.workflows.calendar_facts import read_report_day
        from healthzip.workflows.period_report import create_report, load_report

        report = create_report(repo, {"timezone": "Asia/Shanghai", "cutoff_time": NOW},
                               period="month", report_month=DAY[:7], display_count=2, knowledge_root=tmp_path / "no-knowledge")
        day = read_report_day(repo, load_report(repo, report["report_id"]), DAY)
        assert day["activity_counts"] == {"confirmed_count": 1, "pending_record_count": 0}
        assert day["activities"][0]["duration_seconds"] == 2400
        print(json.dumps(day["activities"], default=str))


@pytest.mark.parametrize("version,source", [(None, "Runner"), (1, "Runner"), ("invalid", "Runner"), (2, "")])
def test_unsupported_order_requires_user_choice(tmp_path, version, source):
    with closing(Repository(tmp_path / "workout.db")) as repo:
        upload(repo, 1, 50, 450, source=source)
        result = upload(repo, version, 40, 350, source=source)
        assert totals(repo)["workout_count"] == 0
        assert result.category_counts["workout_energy"]["interval_pending"] == 1
        from healthzip.db.apple_intervals import pending_intervals, resolve_interval

        review, = pending_intervals(repo)
        assert len(review["rows"]) == 2 and not samples_as_of(repo, NOW, "workout_statistic")
        upload(repo, None, 41, 355, source=source)
        target = review["rows"][-1]["id"]
        with pytest.raises(ValueError, match="stale"):
            resolve_interval(repo, review["token"], target)
        current, = pending_intervals(repo)
        resolve_interval(repo, current["token"], target)
        assert not list(pending_intervals(repo))
        upload(repo, 1, 50, 450, source=source)
        assert totals(repo)["energy_kcal"] == 350
        assert len(samples_as_of(repo, NOW, "workout_event")) == 1


def test_simultaneous_independent_identifiers_and_separate_sources(tmp_path):
    with closing(Repository(tmp_path / "workout.db")) as repo:
        upload(repo, 1, 40, 350)
        upload(repo, 2, 40, 350, key="another")
        assert totals(repo)["workout_count"] == 2
        assert build_activity_profiles(repo, **WINDOW)["coverage"]["eligible_workouts"] == 2
        upload(repo, 3, 50, 450, source="Cyclist")
        assert totals(repo)["workout_count"] == 3
        upload(repo, 4, 40, 380)
        review, = [r["energy_review"] for r in workout_inventory(repo)["rows"] if r["energy_review"]]
        assert {v["kcal"] for v in review["variants"]} == {350, 380}
        assert totals(repo)["workout_count"] == 3


def test_moving_start_and_returning_to_a_previous_window(tmp_path):
    with closing(Repository(tmp_path / "workout.db")) as repo:
        upload(repo, 1, 50, 450)
        upload(repo, 2, 50, 400, start="22:55")
        assert totals(repo)["energy_kcal"] == 400
        upload(repo, 3, 50, 450)
        assert totals(repo)["energy_kcal"] == 450
        upload(repo, 2, 50, 400, start="22:55")
        assert totals(repo)["energy_kcal"] == 450


def test_replaying_a_retired_interval_cannot_expose_late_child_data(tmp_path):
    with closing(Repository(tmp_path / "workout.db")) as repo:
        upload(repo, 1, 50, 450)
        upload(repo, 2, 40, 350)
        upload(repo, 1, 50, 450)
        archive = repo.path.with_suffix(".zip")
        with ZipFile(archive) as zf:
            first = zf.read("apple_health_export/export.xml")
        with ZipFile(archive, "w") as zf:
            zf.writestr("apple_health_export/export.xml", first.replace(b'sum="445"', b'sum="440"'))
        receipt = import_apple_zip(archive, repo)
        assert receipt.category_counts["new_children"]["statistics"] == 1
        assert repo.one("SELECT count(*) FROM workout_statistic")[0] == 3
        assert [s["sum_value"] for s in samples_as_of(repo, NOW, "workout_statistic")] == [345]
        assert totals(repo)["energy_kcal"] == 350


def test_settings_displays_and_confirms_pending_interval(tmp_path):
    from streamlit.testing.v1 import AppTest

    db = tmp_path / "ambiguous.db"
    with closing(Repository(db)) as repo:
        upload(repo, 1, 50, 450)
        upload(repo, None, 40, 350)
    from healthzip.db.workspace import activate
    selected = activate(db)
    app = AppTest.from_string(f"""
import streamlit as st
from healthzip.ui.settings_page import render_settings
st.session_state.setdefault('activation_id', {selected["activation_id"]!r})
st.session_state.setdefault('database_path', {str(db)!r})
st.session_state.setdefault('settings_section','导入与同步')
render_settings()
""", default_timeout=60).run()
    assert not app.exception and any("起止时间有分歧" in w.value for w in app.warning)
    radio = next(r for r in app.radio if r.label == "计入哪一场运动")
    print(json.dumps(dict(choices=radio.options), ensure_ascii=False))
    radio.set_value(2).run()
    button = next(b for b in app.button if b.label == "确认运动时间版本")
    button.click().run()
    assert not app.exception and not any("起止时间有分歧" in w.value for w in app.warning)
    with closing(Repository(db)) as repo:
        assert totals(repo)["energy_kcal"] == 350


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("secondary", [None, "different"])
def test_shared_uuid_does_not_disappear_when_export_has_two_ids(tmp_path, reverse, secondary):
    db = tmp_path / "track.db"
    uid = "12ea6002-a794-40aa-ae94-7eb0384fb709"
    older, newer = (1, 50, 450, "primary"), (2, 40, 350, secondary)
    for version, minutes, energy, label in ([newer, older] if reverse else [older, newer]):
        with closing(Repository(db)) as repo:
            upload(repo, version, minutes, energy, key=label, uuid=uid)
    with closing(Repository(db)) as repo:
        result = totals(repo)
        if secondary is None:
            assert (result["workout_count"], result["duration_seconds"], result["energy_kcal"]) == (1, 2400, 350)
        else:
            from healthzip.db.apple_intervals import pending_intervals
            assert result["workout_count"] == 0
            group, = pending_intervals(repo)
            assert len(group["rows"]) == 2


def test_alternating_workout_identifiers_retain_common_source_proof(tmp_path):
    db = tmp_path / "identifiers.db"
    uid = "12ea6002-a794-40aa-ae94-7eb0384fb709"
    for version, uuid, name in [(1, uid, "same"), (2, uid, None), (3, None, "same"), (4, uid, None)]:
        with closing(Repository(db)) as repo:
            upload(repo, version, 50 - version, 450 - version, key=name, uuid=uuid)
            result = totals(repo)
            assert (result["workout_count"], result["energy_kcal"]) == (1, 450 - version)



@pytest.mark.parametrize("order", list(permutations((1, 2, 3))))
def test_measurement_only_revision_retains_its_window_in_all_orders(tmp_path, order):
    from healthzip.analytics.body_metrics import analyze_body_metric

    db = tmp_path / "children.db"
    latest, first_cutoff = 0, None
    start = datetime.fromisoformat(f"{DAY}T13:15:00+08:00")
    ends = {v: start + timedelta(minutes=m) for v, m in [(1, 50), (2, 40), (3, 50), (4, 50)]}

    def expect(repo, cutoff, v):
        parent, = samples_as_of(repo, cutoff, "workout")
        assert datetime.fromisoformat(parent["end_utc"]) == ends[v]
        stats = samples_as_of(repo, cutoff, "workout_statistic")
        assert {s["workout_id"] for s in stats} == {parent["id"]}
        assert sorted((s["unit"], s["sum_value"] or s["average_value"]) for s in stats) == [
            ("count/min", 110 + v), ("km", 4 + v)]
        distances = analyze_body_metric(repo, "distance_walking_running_m", **dict(WINDOW, cutoff_time=cutoff))
        assert [s["current"]["recorded_total"] for s in distances["value"]["streams"]] == [(4 + v) * 1000]
        print(json.dumps(dict(order=order, cutoff=cutoff, version=v, parent=parent["id"], stats=stats), default=str))

    for n, v in enumerate([*order, 3, 1, 2, 4, 1, 3]):
        # There are no header measurements. The two statistics belong to
        # the exact version of this observation, even when endpoints recur.
        latest = max(latest, v)
        tree = Element("HealthData")
        SubElement(tree, "ExportDate", value=str(n))
        stamps = dict(startDate=start.strftime("%Y-%m-%d %H:%M:%S %z"),
                      endDate=ends[v].strftime("%Y-%m-%d %H:%M:%S %z"))
        workout = SubElement(tree, "Workout", sourceName="Runner", device="watch",
                             workoutActivityType="HKWorkoutActivityTypeRunning", **stamps)
        SubElement(workout, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value="event")
        SubElement(workout, "MetadataEntry", key="HKMetadataKeySyncVersion", value=str(v))
        SubElement(workout, "WorkoutStatistics", type="HKQuantityTypeIdentifierHeartRate",
                   unit="count/min", average=str(110 + v), **stamps)
        SubElement(workout, "WorkoutStatistics", type="HKQuantityTypeIdentifierDistanceWalkingRunning",
                   unit="km", sum=str(4 + v), **stamps)
        archive = db.with_suffix(".zip")
        with ZipFile(archive, "w") as out:
            out.writestr("apple_health_export/export.xml", tostring(tree))
        with closing(Repository(db)) as repo:
            result = import_apple_zip(archive, repo)
            assert result.status == "completed"
            first_cutoff = first_cutoff or repo.one("SELECT max(published_at) FROM fact_publication")[0]
            expect(repo, NOW, latest)
            expect(repo, first_cutoff, order[0])
    with closing(Repository(db)) as repo:
        assert repo.one("SELECT count(*) FROM workout_statistic")[0] == 8
        assert not repo.rows("PRAGMA foreign_key_check")


@pytest.mark.parametrize("table", ["workout_statistic", "workout_event"])
def test_child_update_miss_rolls_back_whole_interval_choice(tmp_path, table):
    from healthzip.db.apple_intervals import pending_intervals, resolve_interval

    with closing(Repository(tmp_path / "activity.db")) as repo:
        upload(repo, None, 50, 450)
        upload(repo, None, 40, 350)
        review, = pending_intervals(repo)
        target = review["rows"][-1]["id"]
        repo.conn.execute(f"""CREATE TEMP TRIGGER miss BEFORE UPDATE ON {table}
            WHEN NEW.record_status='active' BEGIN SELECT RAISE(IGNORE); END""")
        with pytest.raises(ValueError, match="stale_workout_interval"):
            resolve_interval(repo, review["token"], target)
        assert list(pending_intervals(repo)) == [review]
        assert totals(repo)["workout_count"] == 0
        repo.conn.execute("DROP TRIGGER miss")
        resolve_interval(repo, review["token"], target)
        assert totals(repo)["energy_kcal"] == 350
        for children in ("workout_statistic", "workout_event"):
            assert [r["workout_id"] for r in samples_as_of(repo, NOW, children)] == [target]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("known_first", [False, True])
@pytest.mark.parametrize("version,minutes,expected", [(1, 50, 3000), (2, 40, 2400), (1, 40, None)])
def test_missing_device_in_one_copy_cannot_double_count_or_revive_old_interval(
        tmp_path, reverse, known_first, version, minutes, expected):
    from healthzip.analytics.workouts import scoped_workout_inventory
    from healthzip.db.apple_intervals import pending_intervals

    ordered = [(1, 50, "watch" if known_first else None), (version, minutes, None if known_first else "watch")]
    if reverse:
        ordered.reverse()
    with closing(Repository(tmp_path / "missing-device.db")) as repo:
        for i, (v, duration, device) in enumerate(ordered * 2):
            upload(repo, v, duration, 9 * duration, device=device)
            if i == 0:
                before = repo.one("SELECT max(published_at) FROM fact_publication")[0]
                continue
            count = int(expected is not None)
            total = totals(repo)
            assert (total["workout_count"], total["duration_seconds"]) == (count, expected)
            assert total["energy_kcal"] == (expected * 9 / 60 if count else None)
            rows = scoped_workout_inventory(repo, **WINDOW)["rows"]
            assert [r["duration_seconds"] for r in rows] == ([expected] if count else [])
            for sources in ((), ("Runner",)):
                events = calendar_workouts(repo, **WINDOW, source_filter=sources)
                confirmed = [r for r in events if not r.get("count_exclusion_reason")]
                assert [r["duration_seconds"] for r in confirmed] == ([expected] if count else [])
                if count:
                    assert len(events) == 1
                else:
                    assert sorted(r["duration_seconds"] for r in events) == [2400, 3000]
                    assert {r["count_exclusion_reason"] for r in events} == {"workout_interval_conflict"}
                coverage = build_activity_profiles(repo, **WINDOW, source_filter=sources)["coverage"]
                assert coverage == {"eligible_workouts": count, "excluded_workouts": 0 if count else 2}
            assert len(samples_as_of(repo, NOW, "workout_statistic")) == count
            assert len(list(pending_intervals(repo))) == 1 - count
            assert samples_as_of(repo, before, "workout")[0]["duration_seconds"] == ordered[0][1] * 60
        assert repo.one("SELECT count(*) FROM workout")[0] == 2


def test_revision16_missing_device_overlap_is_pending_across_month_boundary(tmp_path, monkeypatch):
    from healthzip.db import apple_intervals

    db = tmp_path / "before-upgrade.db"
    aliases = apple_intervals._aliases

    def old_aliases(row):
        for key in aliases(row):
            yield (*key, row["device"])

    def receipts(repo):
        return [tuple(r) for r in repo.rows("SELECT * FROM source_revision ORDER BY revision_id")]

    with monkeypatch.context() as old, closing(Repository(db)) as repo:
        old.setattr(apple_intervals, "_aliases", old_aliases)
        upload(repo, 1, 50, 450)
        upload(repo, 1, 40, 350, device=None)
        assert totals(repo)["workout_count"] == 2
        original = receipts(repo)
        repo.conn.execute("UPDATE schema_meta SET value='16' WHERE key='repository_migration_revision'")
        repo.conn.commit()
    with closing(Repository(db)) as repo:
        assert receipts(repo) == original
        assert totals(repo)["workout_count"] == 0
        assert not samples_as_of(repo, NOW, "workout", window_start="2025-04-01T00:00:00+08:00",
                                 window_end=WINDOW["window_end"])
        pending, = apple_intervals.pending_intervals(repo)
        target = next(r["id"] for r in pending["rows"] if r["duration_seconds"] == 2400)
        apple_intervals.resolve_interval(repo, pending["token"], target)
        assert totals(repo)["duration_seconds"] == 2400
        assert receipts(repo)[:len(original)] == original


def test_simultaneous_distinct_identifiers_are_independent_with_one_device_missing(tmp_path):
    with closing(Repository(tmp_path / "separate.db")) as repo:
        upload(repo, 1, 40, 350)
        upload(repo, 1, 40, 350, device=None, key="second")
        assert totals(repo)["workout_count"] == 2
        assert build_activity_profiles(repo, **WINDOW)["coverage"]["eligible_workouts"] == 2
        calendar = calendar_workouts(repo, **WINDOW)
        assert len(calendar) == 2 and not any(r.get("count_exclusion_reason") for r in calendar)


def test_late_device_restores_only_latest_measurement(tmp_path):
    from healthzip.db.apple_intervals import pending_intervals, resolve_interval

    with closing(Repository(tmp_path / "return.db")) as repo:
        upload(repo, 1, 50, 450, heart=111)
        upload(repo, 2, 50, 450, heart=112)
        upload(repo, 3, 40, 350, heart=113, device=None)
        early = repo.one("SELECT max(published_at) FROM fact_publication")[0]
        upload(repo, 1, 40, 350, heart=114, device="second")

        def rates(cutoff):
            return sorted(row["average_value"] for row in samples_as_of(repo, cutoff, "workout_statistic")
                          if row["unit"] == "count/min")

        review, = pending_intervals(repo)
        assert rates(early) == [113]
        assert rates(NOW) == [112, 114]
        upload(repo, 4, 50, 450, heart=115)
        with pytest.raises(ValueError, match="stale"):
            resolve_interval(repo, review["token"], review["choices"][0])
        assert rates(NOW) == [114, 115]
        assert rates(early) == [113]
