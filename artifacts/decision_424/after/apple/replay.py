"""Reproduce synthetic import on an isolated database. Run from project root."""

import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

from healthzip.analytics.body_metrics import analyze_body_metric
from healthzip.analytics.workspaces import analyze_workspace
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.ui.settings_page import import_feedback

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
OUT.mkdir(exist_ok=True, parents=True)
D = datetime(2026, 12, 13, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai"))


def ts(t):
    return t.strftime("%Y-%m-%d %H:%M:%S %z")


def archive(folder, name, variant=0):
    xml = Element("HealthData", locale="zh_CN")
    SubElement(xml, "ExportDate", value=ts(D + timedelta(hours=21, minutes=variant)))

    def rec(k, val, h, unit, source="家用秤", a=None, extra=None):
        args = dict(
            type=("HKQuantityTypeIdentifier" if unit else "HKCategoryTypeIdentifier") + k,
            value=str(val),
            sourceName=source,
            sourceVersion="1",
            device=source + " 01",
            startDate=ts(D + timedelta(hours=h if a is None else a)),
            endDate=ts(D + timedelta(hours=h)),
            creationDate=ts(D + timedelta(hours=h)),
        )
        if unit:
            args.update(unit=unit)
        r = SubElement(xml, "Record", args)
        for key, v in (extra or {}).items():
            SubElement(r, "MetadataEntry", key=key, value=str(v))
        return r

    rec("BodyMass", 81, -16, "kg")
    rec("BodyMass", 78, 8, "kg")
    rec(
        "BodyMass",
        80 if variant == 1 else 82,
        20,
        "kg",
        extra={
            "HKMetadataKeySyncIdentifier": "scale-dec13-20",
            "HKMetadataKeySyncVersion": 2 if variant == 1 else 1,
        },
    )
    rec("BodyMass", 74, -15, "kg", "旅行秤")
    rec("MenstrualFlow", "HKCategoryValueMenstrualFlowMedium", 12, None, "手机")
    rec("StepCount", 500, 9, "count", "腕表", 8)
    rec("StepCount", 600, 10, "count", "腕表", 9)
    rec("StepCount", 900, 10, "count", "手机", 8)
    rec("StepCount", 300, 0, "count", "腕表", -1)
    for label, src, a, h in [
        ("InBed", "腕表", -2, 8),
        ("AsleepCore", "腕表", -1, 4),
        ("AsleepREM", "腕表", 4, 7),
        ("Awake", "腕表", 2, 2.5),
        ("Asleep", "手机", 1, 7),
    ]:
        rec("SleepAnalysis", "HKCategoryValueSleepAnalysis" + label, h, None, src, a)
    w = SubElement(
        xml,
        "Workout",
        workoutActivityType="HKWorkoutActivityTypeRunning",
        sourceName="腕表",
        startDate=ts(D + timedelta(hours=9)),
        endDate=ts(D + timedelta(hours=10)),
        duration="60",
        durationUnit="min",
    )
    SubElement(
        w,
        "WorkoutStatistics",
        type="HKQuantityTypeIdentifierHeartRate",
        average="138",
        unit="count/min",
        startDate=ts(D + timedelta(hours=9)),
        endDate=ts(D + timedelta(hours=10)),
    )
    SubElement(
        w,
        "WorkoutEvent",
        type="HKWorkoutEventTypePause",
        date=ts(D + timedelta(hours=9.5)),
        duration="1",
    )
    p = folder / name
    with ZipFile(p, "w", ZIP_DEFLATED) as z:
        z.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>")
        z.writestr("apple_health_export/导出.xml", tostring(xml, encoding="utf-8"))
    return p


def counts(db):
    with sqlite3.connect("file:" + str(db) + "?mode=ro", uri=True) as conn:
        return {
            table: conn.execute("SELECT count(*) FROM " + table).fetchone()[0]
            for table in (
                "import_batch",
                "health_sample",
                "cycle_event",
                "workout",
                "workout_statistic",
                "workout_event",
            )
        }


def test_backend():
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        a, b, c = [
            archive(folder, name, variant)
            for name, variant in [("a.zip", 0), ("repacked.zip", 2), ("correction.zip", 1)]
        ]
        db = folder / "test.db"
        repo = Repository(db)
        results = {}
        for label, path, cycle in [
            ("a", a, False),
            ("a_cycle", a, True),
            ("reexport", b, True),
            ("correction", c, True),
        ]:
            result = import_apple_zip(path, repo, include_cycle=cycle)
            kw = dict(
                window_start="2026-12-01T00:00:00+08:00", cutoff_time="2030-01-01T00:00:00+08:00"
            )
            view = analyze_workspace(repo, "体重", **kw)
            s = analyze_workspace(repo, "睡眠", **kw, sleep_window_end="2026-12-14T00:00:00+08:00")
            step = analyze_body_metric(repo, "steps", window_end="2026-12-14T00:00:00+08:00", **kw)
            results[label] = dict(
                receipt=import_feedback(result.as_dict()),
                counts=counts(db),
                weight_raw=[
                    list(r)
                    for r in repo.rows(
                        "SELECT local_datetime,normalized_value,source_name,record_status,logical_key FROM health_sample WHERE canonical_type='body_mass_kg' ORDER BY id"
                    )
                ],
                weight=view["weight"]["daily"],
                sleep=[
                    dict(date=x["date"], hours=x["sleep_hours"], source=x["source"])
                    for x in s["sleep"]["nights"]
                ],
                steps={
                    r["source"]: [[p["date"], p["value"]] for p in r["points"]]
                    for r in step["value"]["streams"]
                },
            )
        repo.close()
        clean = Repository(folder / "clean.db")
        import_apple_zip(c, clean, include_cycle=True)
        results["correction_alone"] = {
            "weight": analyze_workspace(clean, "体重", **kw)["weight"]["daily"]
        }
        clean.close()
        (OUT / "backend.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
        print("Backend done", flush=True)


def browser():
    from playwright.sync_api import sync_playwright
    from strength_workbench_browser_check import isolated_app

    with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
        folder = Path(temp)
        zipfile = archive(folder, "a.zip")
        db = folder / ".local/healthzip.sqlite3"
        with isolated_app(Path.cwd(), folder) as base:
            b = pw.chromium.launch(
                executable_path=os.environ["CHROME"],
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            ctx = b.new_context(
                viewport={"width": 390, "height": 844},
                locale="zh-CN",
                color_scheme="light",
                timezone_id="Asia/Shanghai",
            )
            ctx.route(
                "http**/*",
                lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort(),
            )
            p = ctx.new_page()
            p.set_default_timeout(9000)
            out = {}

            def settle():
                p.wait_for_timeout(420)
                p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=16000)
                p.wait_for_timeout(260)

            def nav(n):
                p.goto(base + "/?workspace=" + n)
                p.locator("footer.app-footer").wait_for(timeout=30000)
                settle()

            def snap(label):
                settle()
                out[label] = dict(text=p.locator("body").inner_text(), counts=counts(db))
                (OUT / "browser.json").write_text(json.dumps(out, ensure_ascii=False, indent=2))
                p.screenshot(path=OUT / (label + ".png"))
                print(label, out[label]["text"][:220].replace("\n", " "), flush=True)

            def submit():
                btn = p.get_by_role("button", name="流式导入", exact=True).first
                btn.click()
                settle()
                btn.evaluate("x=>x.scrollIntoView({block:'center'})")

            try:
                nav("settings")
                p.get_by_role("radio", name="导入与同步", exact=True).locator(
                    "xpath=ancestor::label[1]"
                ).first.click()
                settle()
                p.locator("input[type=file]").set_input_files(str(zipfile))
                settle()
                submit()
                snap("first")
                p.get_by_text("保留周期数据导入（可选）", exact=True).first.click()
                submit()
                snap("opt-in")
                for name in ["weight", "activity", "sleep", "overview"]:
                    nav(name)
                    p.get_by_role("radio", name="本月", exact=True).locator(
                        "xpath=ancestor::label[1]"
                    ).first.click()
                    settle()
                    p.evaluate("window.scrollTo(0,0)")
                    snap(name)
            finally:
                b.close()


if __name__ == "__main__":
    test_backend()
    if "--browser" in sys.argv:
        browser()
