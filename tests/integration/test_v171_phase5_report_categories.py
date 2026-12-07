"""Category labels are a reading of the frozen Apple record, not plot values."""

import json
from contextlib import closing

import pytest

from healthzip.analytics.display_format import body_record_reading
from healthzip.db.repository import Repository
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from healthzip.workflows.report_objects import audit_bundle
from tests.training.phase5_report_fixture import (
    BODY_DAY,
    BODY_SOURCE,
    CORE,
    CUTOFF,
    DEEP,
    REVISED_CUTOFF,
    STOOD,
    UNKNOWN,
    ZONE,
    import_fixture,
    sample_correction,
)


def test_apple_categories_read_the_frozen_original_and_never_plot_codes(tmp_path):
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        import_fixture(repo, tmp_path / "synthetic.zip")

        def issue(cutoff):
            return create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period="day",
                report_date=BODY_DAY, knowledge_root=tmp_path / "knowledge")

        report = issue(CUTOFF)
        report_id = report["report_id"]
        day = read_report_day(repo, report, BODY_DAY)
        raw = {row["source_record_id"]: row for row in day["body"]["records"]}
        assert set(raw) == {"deep", "stood", "unknown", "missing", "zero", "rhr"}
        assert all(row["source_name"] == BODY_SOURCE for row in raw.values())
        expected = {"deep": ("深睡", DEEP), "stood": ("站立达标", STOOD),
                    "unknown": (f"{UNKNOWN}（类别尚未映射）", UNKNOWN), "missing": ("读数未记录", None),
                    "zero": ("0.0 kcal", None), "rhr": ("58.0 bpm", None)}
        detail_links = {}
        for track in trajectory_page(repo, report_id, kind="body")["items"]:
            series_id = track["series_id"]
            details = trajectory_detail(repo, report_id, series_id, date=BODY_DAY)
            for item in details["items"]:
                identity = item["row"]["source_record_id"]
                original = raw[identity]
                assert item["row"] == original
                timestamps = json.loads(original["metadata_json"])["original_timestamps"]
                assert timestamps["start"].startswith(BODY_DAY) and timestamps["end"].endswith("+0800")
                assert original["event_start"] and original["event_end"] and item["date"] == BODY_DAY
                assert item["record_ref"] == original["id"] and original["source_revision_id"]
                assert body_record_reading(original) == expected[identity]
                point = next(row for row in details["points"] if row["record_id"] == item["record_ref"])
                if identity in {"deep", "stood", "unknown", "missing"}:
                    assert original["normalized_value"] is None and "value" not in point
                    assert original["category_value"] == original["raw_value"] == expected[identity][1]
                else:
                    assert original["normalized_value"] == point["value"] == (0 if identity == "zero" else 58)
                detail_links[identity] = series_id
        assert set(detail_links) == set(expected)

        bundle = audit_bundle(repo, report_id)
        later = sample_correction(repo, "deep", CORE, CORE, None)
        # A source that stores an integer category code must not create a continuous point.
        sample_correction(repo, "stood", "0", "0", 0)

        def counts():
            return tuple(repo.one(f"SELECT count(*) FROM {table}")[0]
                         for table in ("analysis_run", "report_content_object", "joint_period_report"))

        before_read = counts()
        with closing(Repository(repo.path)) as reopened:
            old = load_report(reopened, report_id)
            assert old["markdown"].encode() == report["markdown"].encode()
            assert audit_bundle(reopened, report_id) == bundle
            old_detail = trajectory_detail(reopened, report_id, detail_links["deep"], record_ref=raw["deep"]["id"])
            assert old_detail["items"][0]["row"] == raw["deep"]
            assert body_record_reading(old_detail["items"][0]["row"]) == ("深睡", DEEP)
        assert counts() == before_read

        revised = issue(REVISED_CUTOFF)
        assert revised["report_id"] != report_id and revised["analysis_run_id"] != report["analysis_run_id"]
        rows = {row["source_record_id"]: row for row in read_report_day(repo, revised, BODY_DAY)["body"]["records"]}
        assert rows["deep"]["source_revision_id"] == later != raw["deep"]["source_revision_id"]
        assert body_record_reading(rows["deep"]) == ("核心睡眠", CORE)
        checked = trajectory_detail(repo, revised["report_id"], detail_links["stood"], record_ref=rows["stood"]["id"])
        assert body_record_reading(checked["items"][0]["row"]) == ("站立达标", "0")
        assert all("value" not in row for row in checked["points"])


@pytest.mark.parametrize(("row", "reading"), [
    ({"canonical_type": "stand_hour", "raw_type": "HKCategoryTypeIdentifierAppleStandHour",
      "value": None, "normalized_value": 0}, ("站立达标", "0")),
    ({"canonical_type": "sleep_stage", "unit": "min", "value": 30}, ("30.0 分钟", None)),
    ({"canonical_type": "steps", "value": None, "normalized_value": None,
      "raw_value": "0", "raw_unit": "count"}, ("0 count", None)),
])
def test_frozen_category_and_quantity_fallbacks_follow_their_field_semantics(row, reading):
    assert body_record_reading(row) == reading
