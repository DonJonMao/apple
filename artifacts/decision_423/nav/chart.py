import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

from calendar_app import SUNDAY, isolated_app
from playwright.sync_api import sync_playwright

root = Path(os.environ["ROOT"])
out = Path(__file__).resolve().parent
test = sys.argv[1]
dir = out / test
dir.mkdir(exist_ok=False)
db = dir / ".local/healthzip.sqlite3"
T = datetime(2026, 12, 13, 8, 0, tzinfo=ZoneInfo("Asia/Shanghai"))


def date(t):
    return t.strftime("%Y-%m-%d %H:%M:%S %z")


def fixture(name, mode):
    xml = Element("HealthData", locale="zh_CN")
    SubElement(xml, "ExportDate", value=date(T + timedelta(hours=1)))

    def rec(t, key, v, u=None, who="Z 主手表", hours=None):
        args = dict(
            sourceName=who,
            sourceVersion="1",
            device="合成设备",
            type="HKQuantityTypeIdentifier" + key,
            value=str(v),
            startDate=date(t),
            endDate=date(t),
            creationDate=date(t),
        )
        if hours:
            args.update(
                startDate=date(t - timedelta(hours=hours)),
                type="HKCategoryTypeIdentifierSleepAnalysis",
            )
        if u:
            args["unit"] = u
        SubElement(xml, "Record", args)

    if mode in ["workouts", "all"]:
        for i, sport, mins, km in [
            (9, "Swimming", 46, 1.4),
            (4, "Running", 35, 5.5),
            (1, "Cycling", 40, 16),
        ]:
            end = T - timedelta(days=i)
            SubElement(
                xml,
                "Workout",
                workoutActivityType="HKWorkoutActivityType" + sport,
                sourceName="Z 主手表",
                sourceVersion="1",
                device="合成设备",
                startDate=date(end - timedelta(minutes=mins)),
                endDate=date(end),
                creationDate=date(end),
                duration=str(mins),
                durationUnit="min",
                totalDistance=str(km),
                totalDistanceUnit="km",
                totalEnergyBurned="210",
                totalEnergyBurnedUnit="kcal",
            )
    if mode in ["all", "body"]:
        for i in reversed(range(7)):
            t = T - timedelta(days=i)
            if i in (6, 5):
                rec(t, "RestingHeartRate", 91, "count/min", "A 旅行表")
                rec(t, "BodyMass", 89, "kg", "A 旅行表")
                rec(t, "", "HKCategoryValueSleepAnalysisAsleepCore", who="A 旅行表", hours=3)
            if i > 4:
                continue
            rec(t, "RestingHeartRate", 60 + 2 * i, "count/min")
            rec(t, "HeartRateVariabilitySDNN", 38 + i % 5, "ms")
            rec(t, "BodyMass", 80.4 + i * 0.1, "kg")
            rec(t, "StepCount", 8000 + i * 80, "count")
            if i != 3:
                rec(t, "", "HKCategoryValueSleepAnalysisAsleepCore", hours=7.5 if i else 5.5)
            if i % 3 == 0:
                rec(t, "VO2Max", 40 - i * 0.1, "mL/min·kg")
    if mode == "unknown":
        rec(T, "SyntheticMetric", 2000, "count")
    with ZipFile(dir / (name + ".zip"), "w", ZIP_DEFLATED) as z:
        z.writestr("apple_health_export/export.xml", tostring(xml))
    return dir / (name + ".zip")


a = fixture("sports", "workouts")
b = fixture("body", "body")
c = fixture("unsupported", "unknown")
sync = dir / "sync"
sync.mkdir()
(sync / "updates.json").write_text(
    json.dumps(
        dict(
            data=dict(
                metrics=[
                    dict(
                        name="weight_body_mass",
                        units="kg",
                        data=[
                            dict(
                                qty=80.7,
                                date=date(T + timedelta(hours=1)),
                                id="q1",
                                source="Z 主手表",
                            )
                        ],
                    )
                ]
            )
        )
    )
)
states = []
errors = []
blocked = []


def settle(p):
    p.wait_for_timeout(450)
    p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=15000)
    p.wait_for_timeout(350)


def snap(label, full=False):
    settle(p)
    txt = p.locator("body").inner_text()
    (dir / (label + ".txt")).write_text(txt)
    p.screenshot(path=dir / (label + ".png"), full_page=full)
    print(label, txt[:275].replace("\n", " "), flush=True)
    with sqlite3.connect("file:" + str(db) + "?mode=ro", uri=True) as conn:
        counts = {
            n: conn.execute("select count(*) from " + n).fetchone()[0]
            for n in ["health_sample", "workout", "import_batch", "analysis_run", "workflow_run"]
        }
        last = conn.execute("select * from import_batch order by id desc limit 1").fetchone()
    states.append(
        dict(
            label=label,
            page=p.url.split("?")[-1],
            dims=p.evaluate(
                "[innerWidth,document.documentElement.scrollWidth,window.scrollY,document.body.scrollHeight]"
            ),
            counts=counts,
            last=last,
        )
    )
    (dir / "results.json").write_text(
        json.dumps(
            dict(states=states, errors=errors, blocked=blocked), ensure_ascii=False, indent=2
        )
    )


def button(n):
    p.get_by_role("button", name=n, exact=True).first.click(timeout=6500)


def radio(n):
    p.get_by_role("radio", name=n, exact=True).locator("xpath=ancestor::label[1]").first.click(
        timeout=5000
    )


def nav(n):
    p.goto(base + "/?workspace=" + n)
    p.locator("footer.app-footer").wait_for(timeout=25000)
    settle(p)


def top():
    settle(p)
    p.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
    p.wait_for_timeout(180)


def upload(f, label):
    p.locator("input[type=file]").set_input_files(str(f))
    settle(p)
    button("流式导入")
    settle(p)
    p.get_by_text("流式导入", exact=True).first.evaluate("x=>x.scrollIntoView({block:'center'})")
    snap(label)


with isolated_app(root, dir) as base, sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.environ["CHROME"],
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844},
        locale="zh-CN",
        color_scheme="light",
        timezone_id="Asia/Shanghai",
    )
    ctx.route(
        "http**/*",
        lambda rt: (
            rt.continue_()
            if rt.request.url.startswith(base + "/")
            else (blocked.append(rt.request.url), rt.abort())
        ),
    )
    p = ctx.new_page()
    p.clock.install(time=SUNDAY)
    p.on("pageerror", lambda e: errors.append(str(e)))
    try:
        nav("overview")
        button("导入与同步")
        settle(p)
        upload(b, "01-two")

        series = {}
        for name in ["light", "dark"]:
            p.emulate_media(color_scheme=name)
            nav("overview")
            el = p.locator("[data-testid=stPlotlyChart]").first
            el.wait_for()
            el.evaluate("x=>x.scrollIntoView({block:'center'})")
            snap("chart-" + name)
            series[name] = el.evaluate(
                """x=>['.main-svg','.plotbg','.bglayer .bg','.xtick text','.ytick text','.point'].map(sel=>{const el=x.querySelector(sel);if(!el)return null;const s=getComputedStyle(el);return {sel,fill:s.fill,color:s.color,bg:s.backgroundColor,opacity:s.opacity,size:s.fontSize}})"""
            )
            print(series[name])
        (dir / "chart.json").write_text(json.dumps(series, indent=2))
    finally:
        browser.close()
