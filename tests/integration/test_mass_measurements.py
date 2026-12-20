"""Cross-entry mass selection using synthetic XML and literal support sets."""

from contextlib import closing
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.body_metrics import analyze_questions
from healthzip.analytics.workspace_summary import workspace_summary
from healthzip.analytics.workspaces import analyze_workspace
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.ui.body_pages import weight_rows
from tests.muscle_judgment_fixture import BENCH, CHEST, EQUIPMENT, _session, training_clock
from tests.synthetic_arrival import fixture_sql

DAY = "2026-11-16"
SCOPE = dict(window_start="2026-11-01T00:00:00+08:00", window_end="2026-12-01T00:00:00+08:00",
             cutoff_time="2098-12-01T00:00:00+08:00")


def build(repo, tmp_path, records):
    root = Element("HealthData")
    for device, hour, weight in records:
        when = f"{DAY} {hour:02d}:00:00 +0800"
        SubElement(root, "Record", type="HKQuantityTypeIdentifierBodyMass", sourceName="Lab scale",
                   device=device, startDate=when, endDate=when, unit="kg", value=str(weight))
    path = tmp_path / "scale.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("apple_health_export/export.xml", tostring(root))
    assert import_apple_zip(path, repo).records_inserted == len(records)
    from healthzip.training.service import TrainingService

    with training_clock("2026-10-01T12:00:00+08:00"):
        name, kind, *_ = EQUIPMENT[BENCH]
        TrainingService(repo).create_equipment(name, kind, equipment_id=name)
    _session(repo, DAY, {BENCH: 8}, order=(BENCH,), target=CHEST)
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-17T01:00:00+08:00' WHERE table_name='health_sample'")
    repo.conn.commit()


@pytest.mark.parametrize("invalid", [0, -12])
def test_nonpositive_excluded_before_statistics_and_attribution(tmp_path, invalid):
    with closing(Repository(tmp_path / "case.db")) as db:
        build(db, tmp_path, [("X", 10, 76), ("X", 11, invalid)])
        view = analyze_workspace(db, "体重", **SCOPE)
        assert [r["体重（kg）"] for r in weight_rows(view)] == [76]
        assert db.one("SELECT raw_value FROM health_sample WHERE id=2")[0] == str(invalid)
        metric = view["workspace_scope"]["metrics"]["BODY-MASS-DAILY"]
        assert metric["source_record_ids"] == ["health_sample:1"]
        assert {"id": "health_sample:2", "reason": "nonpositive_body_mass"} in metric["exclusions"]
        q = analyze_questions(db, question_ids=["W5"], **SCOPE)[0]
        ratio, = (r for r in q["rows"] if r["type"] == "relative_load")
        assert ratio["mass_kg"] == 76 and ratio["load_per_kg"] == pytest.approx(60/76)
        assert ratio["mass_visibility"] == "retrospective"
        assert ratio["mass_source_revision_id"] == db.one(
            "SELECT revision_id FROM source_revision WHERE table_name='health_sample' AND record_id=1")[0]
        assert ratio["revision"] and ratio["set_id"] and ratio["session_exercise_id"]


@pytest.mark.parametrize("second_device", ["B", "A"])
@pytest.mark.parametrize("reverse", [False, True])
def test_tied_mass_has_all_sources_and_no_arbitrary_divisor(tmp_path, second_device, reverse):
    with closing(Repository(tmp_path / "tie.db")) as db:
        records = [("B", 7, 81), (second_device, 7, 74)]
        build(db, tmp_path, records[::-1] if reverse else records)
        q = analyze_questions(db, question_ids=["W5"], **SCOPE)[0]
        assert not [r for r in q["rows"] if r["type"] == "relative_load"]
        unresolved, = (r for r in q["rows"] if r["type"] == "relative_load_ambiguous")
        assert sorted(m["value"] for m in unresolved["candidates"]) == [74, 81]
        assert {m["source_record_id"] for m in unresolved["candidates"]} == {"health_sample:1", "health_sample:2"}
        assert "并列" in q["observation"] and "待核" in q["observation"]
        if second_device == "B":
            assert weight_rows(analyze_workspace(db, "体重", **SCOPE))[0]["体重（kg）"] == 77.5


def test_same_device_keeps_its_label_across_selected_periods(tmp_path):
    with closing(Repository(tmp_path / "stable.db")) as db:
        build(db, tmp_path, [("Z", 6, 76), ("A", 9, 77)])
        detail = weight_rows(analyze_workspace(db, "体重", **SCOPE))
        # Set a fixed observation arrival, independent of the wall clock running this test.
        fixture_sql(db.conn, "UPDATE source_revision SET available_at='2026-11-16T10:30:00+08:00' WHERE table_name='health_sample'")
        db.conn.commit()
        period = workspace_summary(db, "总览", cutoff_time="2026-11-30T20:00:00+08:00", period="month")
        labels = {row["value"]: row["source"] for row in period["periods"][0]["facts"] if row["label"] == "体重"}
        assert len(set(labels.values())) == 2
        assert {r["体重（kg）"]: r["来源"] for r in detail} == labels
        q = analyze_questions(db, question_ids=["W5"], **SCOPE)[0]
        ratio, = (r for r in q["rows"] if r["type"] == "relative_load")
        assert ratio["mass_kg"] == 77 and ratio["scale_source"] == labels[77]
        assert ratio["mass_visibility"] == "pretraining"


def test_legacy_normalized_body_mass_does_not_authorize_unverified_units(tmp_path):
    from datetime import date, datetime, timezone

    from healthzip.analytics.core import weight_analysis
    from tests.unit.test_v13_legacy_regressions import sample

    with closing(Repository(tmp_path / "legacy.db")) as repo:
        # The legacy helper copies day.date() as local_date. Keep all rows
        # on a single day inside weight_analysis's host-calendar window.
        day = datetime.combine(date.today(), datetime.min.time(), tzinfo=timezone.utc)
        for value in (83, 0, -17, 94, 97):
            sample(repo, "body_mass_kg", value, day)
        repo.conn.execute("UPDATE health_sample SET unit_status='unit_unverified' WHERE id=4")
        repo.conn.execute("UPDATE health_sample SET raw_unit='unknown',raw_value='97' WHERE id=5")
        result = weight_analysis(repo)
        assert [r["kg"] for r in result["daily"]] == [83]
        assert {r["id"]: r["reason"] for r in result["exclusions"]} == {
            "health_sample:2": "nonpositive_body_mass",
            "health_sample:3": "nonpositive_body_mass",
            "health_sample:4": "numeric_value_or_unit_unverified",
            "health_sample:5": "numeric_value_or_unit_unverified",
        }
        assert repo.one("SELECT normalized_unit FROM health_sample WHERE id=1")[0] is None
