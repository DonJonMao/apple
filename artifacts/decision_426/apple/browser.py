"""Run from a 4.25 / 4.26 checkout with CHROME configured and a fresh output directory."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from healthzip.analytics.body_metrics import analyze_body_metric
from healthzip.analytics.workouts import _totals, scoped_workout_inventory
from healthzip.db.repository import Repository

sys.path.insert(0, str(Path.cwd() / "artifacts/decision_423/nav"))
calendar = __import__("calendar_app")
calendar.SUNDAY = datetime.fromisoformat("2026-12-15T17:00:00+08:00")
scope = dict(
    window_start="2026-12-11T00:00:00+08:00",
    window_end="2026-12-12T00:00:00+08:00",
    cutoff_time="2099-01-01T00:00:00Z",
)


def make(path, step):
    xml = Element("HealthData")
    SubElement(xml, "ExportDate", value=f"Synthetic-{step}")
    for hour, kg in ((8, 78), (18, 82 if step == 1 else 80)):
        at = f"2026-12-11 {hour:02d}:00:00 +0800"
        w = SubElement(
            xml,
            "Record",
            type="HKQuantityTypeIdentifierBodyMass",
            unit="kg",
            sourceName="模拟秤",
            device="秤 A",
            uuid=f"22345678-90ab-4def-89ab-1234567890{hour:02d}",
            value=str(kg),
            startDate=at,
            endDate=at,
        )
        for tag in "ab" if step != 3 else "ba":
            SubElement(w, "MetadataEntry", key="tag", value=tag)
    for hour in (11, 14):
        times = dict(
            startDate=f"2026-12-11 {hour}:00:00 +0800", endDate=f"2026-12-11 {hour + 1}:00:00 +0800"
        )
        w = SubElement(
            xml,
            "Workout",
            **times,
            workoutActivityType="HKWorkoutActivityTypeRunning",
            sourceName="模拟腕表",
            device="腕表 A",
            duration="60",
            durationUnit="min",
        )
        if hour == 11:
            w.set("totalEnergyBurned", "350")
            w.set("totalEnergyBurnedUnit", "kcal")
            w.set("totalDistance", {1: "4.001", 2: "4001", 3: "4.2"}[step])
            w.set("totalDistanceUnit", "m" if step == 2 else "km")
        else:
            SubElement(
                w,
                "WorkoutStatistics",
                **times,
                type="HKQuantityTypeIdentifierActiveEnergyBurned",
                unit="kcal",
                sum="320" if step == 1 else "350",
            )
        SubElement(w, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value=f"session-{hour}")
        SubElement(
            w, "MetadataEntry", key="HKMetadataKeySyncVersion", value="1" if step < 3 else "2"
        )
    with ZipFile(path, "w") as z:
        z.writestr("apple_health_export/export.xml", tostring(xml, encoding="utf-8"))


def snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        weights = [
            dict(r)
            for r in conn.execute(
                "SELECT id,raw_value,record_status FROM health_sample ORDER BY id"
            )
        ]
        sessions = [
            dict(r)
            for r in conn.execute(
                "SELECT id,distance_value,duration_seconds,energy_value,record_status FROM workout ORDER BY id"
            )
        ]
        revisions = conn.execute("SELECT count(*) FROM source_revision").fetchone()[0]
    with closing(Repository(path)) as reader:
        rows = scoped_workout_inventory(reader, **scope)["rows"]
        body = analyze_body_metric(reader, "body_mass_kg", **scope)
        day = [p["value"] for s in body["value"]["streams"] for p in s["points"]]
        energy = analyze_body_metric(reader, "active_energy_kcal", **scope)
        active = [s["current"]["recorded_total"] for s in energy["value"]["streams"]]
    return dict(
        weights=weights,
        sessions=sessions,
        revisions=revisions,
        day=day,
        active=active,
        totals=_totals(rows),
    )


def run(out, width, fixed):
    out.mkdir(parents=True)
    with (
        TemporaryDirectory() as td,
        calendar.isolated_app(Path.cwd(), Path(td)) as url,
        sync_playwright() as pw,
    ):
        work = Path(td)
        db = work / ".local/healthzip.sqlite3"
        browser = pw.chromium.launch(
            executable_path=os.environ["CHROME"], args=["--no-sandbox", "--disable-dev-shm-usage"]
        )
        context = browser.new_context(
            viewport=dict(width=width, height=844 if width < 800 else 900),
            timezone_id="Asia/Shanghai",
            locale="zh-CN",
            color_scheme="light" if width == 390 else "dark",
        )
        blocked = []
        errors = []
        context.route(
            "http**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(url + "/")
                else (blocked.append(route.request.resource_type), route.abort())
            ),
        )
        p = context.new_page()
        p.on("pageerror", lambda e: errors.append(type(e).__name__))
        p.clock.install(time=calendar.SUNDAY)
        p.set_default_timeout(20000)
        events = []

        def wait():
            p.wait_for_timeout(350)
            p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=60000)
            p.wait_for_timeout(300)
            assert not p.get_by_test_id("stException").count()

        def photo(name, center=None):
            wait()
            if center:
                center.evaluate("e=>e.scrollIntoView({block:'center'})")
            else:
                p.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
            p.wait_for_timeout(350)
            visible = p.locator("body").inner_text()
            assert all(t not in visible for t in ("/home/", "/run/user/", td))
            p.screenshot(
                path=out / (name + ".png"), mask=[p.get_by_role("textbox", name="SQLite 路径")]
            )
            dims = p.get_by_test_id("stMain").evaluate(
                "e=>[innerWidth,e.clientWidth,e.scrollWidth,getComputedStyle(document.documentElement).fontSize]"
            )
            entry = dict(name=name, dimensions=dims, text=visible, **snapshot(db))
            events.append(entry)
            (out / "steps.json").write_text(
                json.dumps(
                    dict(browser=browser.version, steps=events, errors=errors, blocked=blocked),
                    ensure_ascii=False,
                    indent=2,
                )
            )
            print(name, entry["totals"], flush=True)
            assert dims[1] >= dims[2]
            return entry

        def button(label):
            p.get_by_role("button", name=label, exact=True).first.click()
            wait()

        def choose(label):
            p.get_by_role("radio", name=label).first.locator("xpath=ancestor::label[1]").click()
            wait()

        def menu(label):
            if width >= 800:
                choose(label)
            else:
                p.get_by_role("button", name="菜单 · ").first.click()
                p.get_by_test_id("stPopoverBody").get_by_role(
                    "button", name=label, exact=True
                ).first.click()
                wait()

        def upload(step):
            path = work / f"synthetic-{step}.zip"
            make(path, step)
            p.locator("input[type=file]").set_input_files(str(path))
            wait()
            button("流式导入")

        try:
            p.goto(url + "/")
            p.locator("footer.app-footer").wait_for(timeout=50000)
            wait()
            if width == 320:
                p.add_style_tag(content="html {font-size:150%!important}")
            button("导入与同步")
            upload(1)
            upload(2)
            imported = photo("import", p.get_by_role("button", name="流式导入").first)
            if fixed:
                assert (
                    imported["day"] == [78]
                    and imported["totals"]["workout_count"] == 2
                    and not imported["active"]
                )
                button("核对体重记录")
                p.get_by_text("原始明细", exact=True).first.wait_for(timeout=50000)
                photo("weight", p.get_by_role("button", name="确认体重选择").first)
                choose("按 80 kg")
                button("确认体重选择")
                resolved = photo("chosen")
                assert resolved["day"] == [79]
                menu("总览")
                button("导入与同步")
                button("核对运动能量")
            else:
                assert imported["day"] == [80] and imported["totals"]["workout_count"] == 3
                menu("训练")
                choose("运动记录")
            photo("activity")
            if fixed:
                p.locator("summary").filter(has_text="核对能量").first.click()
                action = p.get_by_role("button", name="确认运动能量").first
                photo("energy", action)
                assert action.is_disabled()
                choose("350 kcal")
                action.focus()
                assert action.evaluate(
                    "e=>document.activeElement===e && e.getBoundingClientRect().height>0"
                )
                photo("focused", action)
                p.keyboard.press("Enter")
                result = photo("confirmed")
                assert result["active"] == [350] and result["totals"]["energy_kcal"] == 700
                menu("总览")
                button("导入与同步")
                upload(3)
                button("核对运动记录")
                p.locator("summary").filter(has_text="核对距离").first.click()
                action = p.get_by_role("button", name="确认运动距离").first
                photo("distance", action)
                assert action.is_disabled()
                choose("4.2 km")
                button("确认运动距离")
                result = photo("corrected")
                assert result["sessions"][0]["distance_value"] == 4200
                assert result["totals"]["energy_kcal"] == 700 and result["day"] == [79]
            assert not errors and not blocked
        except Exception:
            (out.parent / (out.name + "-error.txt")).write_text(p.locator("body").inner_text())
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3] == "after")
