"""Separate sample time from publication and import time in independent SQLite workspaces."""

from __future__ import annotations

from contextlib import closing
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.workouts import scoped_workout_inventory, workout_inventory
from healthzip.analytics.workspaces import analyze_workspace
from healthzip.db.apple_history import pending_weights, resolve_weight
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers import apple_xml
from healthzip.science.state import daily_values
from healthzip.ui.body_pages import weight_summaries
from healthzip.ui.settings_page import import_feedback
from tests.synthetic_arrival import fixture_sql

DAY = "2024-03-31"
START = "2024-03-30T00:00:00+08:00"
END = "2024-04-01T00:00:00+08:00"
KNOWN = "2099-01-01T02:00:00+00:00"


@pytest.fixture
def repo(tmp_path):
    with closing(Repository(tmp_path / "isolated.db")) as db:
        yield db


def package(
    repo, name, *, night=82, version=1, sync="scale", scale="home", unit="kg", children=(), more=()
):
    xml = Element("HealthData")
    SubElement(xml, "ExportDate", value=name)

    def mass(value, when, source, raw_unit="kg", identifier=None):
        node = SubElement(
            xml,
            "Record",
            sourceName=source,
            type="HKQuantityTypeIdentifierBodyMass",
            device="portable",
            value=str(value),
            unit=raw_unit,
            startDate=when,
            endDate=when,
        )
        if identifier:
            SubElement(node, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value=identifier)
            SubElement(node, "MetadataEntry", key="HKMetadataKeySyncVersion", value=str(version))

    mass(81, "2024-03-30T08:00:00+08:00", "home")
    mass(78, DAY + "T08:00:00+08:00", "home")
    mass(night, DAY + "T20:00:00+08:00", scale, unit, sync)
    for args in more:
        mass(*args)
    SubElement(
        xml,
        "Record",
        type="HKCategoryTypeIdentifierMenstrualFlow",
        value="sensitive-sentinel",
        startDate=DAY + "T08:00:00+08:00",
        endDate=DAY + "T08:00:00+08:00",
    )
    SubElement(
        xml,
        "Record",
        type="HKQuantityTypeIdentifierStepCount",
        value="50",
        unit="count",
        sourceName="watch",
        startDate=DAY + "T08:00:00+08:00",
        endDate=DAY + "T09:00:00+08:00",
    )
    begin, end = DAY + " 09:00:00 +0800", DAY + " 10:00:00 +0800"
    workout = SubElement(
        xml,
        "Workout",
        sourceName="watch",
        workoutActivityType="HKWorkoutActivityTypeWalking",
        startDate=begin,
        endDate=end,
    )
    SubElement(
        workout,
        "WorkoutStatistics",
        type="HKQuantityTypeIdentifierActiveEnergyBurned",
        startDate=begin,
        endDate=end,
        sum="240",
        unit="kcal",
    )
    for kind, attrs, meta in children:
        child = SubElement(workout, kind, attrs)
        if meta:
            SubElement(child, "MetadataEntry", key="track", value=meta)
    out = repo.path.parent / (name + ".zip")
    with ZipFile(out, "w") as z:
        z.writestr("apple_health_export/export.xml", tostring(xml))
    return out


def view(repo, *, asof=KNOWN, **kwargs):
    return analyze_workspace(
        repo, "体重", window_start=START, window_end=END, cutoff_time=asof, **kwargs
    )


def home(repo, **kwargs):
    return next(x for x in weight_summaries(view(repo, **kwargs)) if x["source"] == "home")


def test_cycle_later_permission_is_narrow_and_idempotent(repo, monkeypatch):
    original = package(repo, "narrow")
    calls = []
    init = apple_xml._record_data

    def spy(attrs, *args):
        calls.append(attrs.get("value"))
        return init(attrs, *args)

    monkeypatch.setattr(apple_xml, "_record_data", spy)
    counts = []
    for include in [False, True, True, False]:
        result = apple_xml.import_apple_zip(original, repo, include_cycle=include)
        counts.append(repo.count("cycle_event"))
        text = import_feedback(result.as_dict())[1]
        assert "sensitive-sentinel" not in text and "已存在" in text
        assert "未选择 1" in text if not include else "未选择 0" in text
        if len(counts) == 1:
            assert "sensitive-sentinel" not in calls
            assert not repo.one(
                "SELECT 1 FROM source_revision WHERE payload_json LIKE '%sentinel%'"
            )
            calls.clear()
    assert calls == ["sensitive-sentinel"]
    assert counts == [0, 1, 1, 1]
    assert repo.count("health_sample") == 5 and repo.one("SELECT count(*) FROM import_batch")[0] == 2
    assert len(samples_as_of(repo, KNOWN, "cycle_event")) == 1


def test_failed_or_unproven_coverage_does_not_block_retry(repo, monkeypatch):
    original = package(repo, "retry")
    apple_xml.import_apple_zip(original, repo)
    repo.conn.execute("UPDATE import_batch SET apple_scope_json=NULL")
    repo.conn.commit()

    def failure(*args):
        raise ValueError("synthetic storage failure")

    with monkeypatch.context() as patch:
        patch.setattr(repo, "insert_cycle_event", failure)
        assert (
            apple_xml.import_apple_zip(original, repo, include_cycle=True).status
            == "partial_failed"
        )
    assert repo.count("cycle_event") == 0
    assert apple_xml.import_apple_zip(original, repo, include_cycle=True).status == "completed"
    assert repo.count("cycle_event") == 1 and repo.count("health_sample") == 5
    assert (
        apple_xml.import_apple_zip(original, repo, include_cycle=True).status == "already_imported"
    )


@pytest.mark.parametrize("reverse,version", [(False, 2), (True, 2), (False, 1)])
def test_uncertain_versions_require_current_explicit_choice(repo, reverse, version):
    old = package(repo, "old")
    new = package(repo, "new", night=80, version=version)
    a, b = (new, old) if reverse else (old, new)
    apple_xml.import_apple_zip(a, repo)
    previous = 79 if reverse else 80
    assert home(repo)["days"][-1]["kg"] == previous
    # Simulate an earlier publication instant without sleeps or wall-clock assumptions.
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2024-04-01T06:00:00Z'")
    repo.conn.commit()
    apple_xml.import_apple_zip(b, repo)
    assert home(repo, asof="2024-04-01T08:00:00Z")["days"][-1]["kg"] == previous
    (group,) = pending_weights(repo)
    assert sorted(v["kg"] for v in group["variants"]) == [80, 82]
    assert home(repo)["days"][-1]["kg"] == 78
    with pytest.raises(ValueError, match="invalid_weight_choice"):
        resolve_weight(repo, group["token"], "arbitrary")
    choice = next(v["fingerprint"] for v in group["variants"] if v["kg"] == 80)
    resolve_weight(repo, group["token"], choice)
    with pytest.raises(ValueError, match="stale"):
        resolve_weight(repo, group["token"], "independent")
    apple_xml.import_apple_zip(old, repo, skip_duplicate_file=False)
    assert not pending_weights(repo)
    assert home(repo)["days"][-1]["kg"] == 79
    assert home(repo, asof="2024-04-01T08:00:00Z")["days"][-1]["kg"] == previous
    assert (
        repo.one(
            "SELECT count(*) FROM health_sample WHERE canonical_type='steps' AND record_status='active'"
        )[0]
        == 1
    )


def test_stale_choice_rejected_after_third_arrival_and_can_confirm_independent(repo):
    for name, qty in [("a", 82), ("b", 80)]:
        apple_xml.import_apple_zip(package(repo, name, night=qty), repo)
    (stale,) = pending_weights(repo)
    apple_xml.import_apple_zip(package(repo, "pounds", night=175, unit="lb"), repo)
    with pytest.raises(ValueError, match="stale"):
        resolve_weight(repo, stale["token"], "independent")
    (current,) = pending_weights(repo)
    resolve_weight(repo, current["token"], "independent")
    assert len(home(repo)["latest"]) == 3
    assert home(repo)["change"] is None


def test_tied_unidentified_samples_and_other_source_do_not_overwrite(repo):
    at = DAY + "T20:00:00+08:00"
    apple_xml.import_apple_zip(
        package(
            repo,
            "multisource",
            more=[(175, at, "home", "lb"), (74, at, "travel", "kg", "scale"), (85, END, "home")],
        ),
        repo,
    )
    assert not pending_weights(repo)
    summary = home(repo)
    assert sorted(v["kg"] for v in summary["latest"]) == pytest.approx([175 * 0.45359237, 82])
    assert summary["change"] is None
    assert len(list(weight_summaries(view(repo)))) == 2
    assert home(repo, timezone_name="Pacific/Auckland")["days"][-1]["date"] == "2024-04-01"
    repo.conn.execute("UPDATE health_sample SET record_status='deleted' WHERE raw_unit='lb'")
    repo.conn.commit()
    summary = home(repo)
    assert summary["latest"][0]["kg"] == 82 and summary["change"] == 1
    assert summary["days"][-1]["kg"] == 80 and summary["days"][-1]["n"] == 2
    assert summary["days"][0]["kg"] == 81
    assert view(repo, asof=END)["weight"]["daily"] == []
    assert view(repo, source_filter=["other"])["weight"]["daily"] == []


def test_explicit_primary_is_distinct_from_latest():
    points = [
        dict(
            id=str(hour),
            canonical_type="body_mass_kg",
            raw_value=value,
            raw_unit="kg",
            event_end=f"{DAY}T{hour}:00:00+08:00",
            source_name="office",
            is_primary=hour == "08",
        )
        for hour, value in [("08", 70), ("10", 74)]
    ]
    day = next(iter(daily_values(points, "body_mass_kg", "Asia/Shanghai").values()))[0]
    assert day["statistic_kind"] == "explicit_primary_record" and day["value"] == 70
    assert day["observations"][-1]["value"] == 74 and day["n"] == 2


def test_workout_multiset_metadata_interval_offset_and_reordering(repo):
    event = ("WorkoutEvent", {"type": "pause", "date": DAY + " 09:20:00 +0800"}, None)
    extra = ("WorkoutEvent", {"type": "pause", "date": DAY + " 09:20:00 +0800"}, "additional")
    stat = (
        "WorkoutStatistics",
        dict(
            type="HKQuantityTypeIdentifierActiveEnergyBurned",
            startDate=DAY + " 09:00:00 +0800",
            endDate=DAY + " 09:30:00 +0800",
            sum="240",
            unit="kcal",
        ),
        None,
    )
    children = [event, event, extra, stat, (stat[0], stat[1], "second"), ("WorkoutEvent", {}, None)]
    for name, order in [("a", children), ("b", children[::-1]), ("c", children[:1])]:
        imported = apple_xml.import_apple_zip(package(repo, name, children=order), repo)
        assert imported.errors_count == 0
        assert repo.count("workout") == 1
        assert len(samples_as_of(repo, KNOWN, "workout_event")) == 4
        assert (
            len(samples_as_of(repo, KNOWN, "workout_statistic", window_start=START, window_end=END))
            == 3
        )
        assert workout_inventory(repo)["rows"][0]["energy_kcal"] == 240
        scope = scoped_workout_inventory(
            repo, window_start=START, window_end=END, cutoff_time=KNOWN
        )
        assert scope["rows"][0]["energy_kcal"] == 240
        assert not scoped_workout_inventory(
            repo, window_start=START, window_end=END, cutoff_time=END
        )["rows"]
    apple_xml.import_apple_zip(package(repo, "more", children=[event] * 3), repo)
    assert len(samples_as_of(repo, KNOWN, "workout_event")) == 5
    assert len(samples_as_of(repo, KNOWN, "workout_event", window_start=START, window_end=END)) == 4
