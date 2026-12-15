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
from strength_workbench_browser_check import BrowserCheck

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
        for i in reversed(range(15)):
            t = T - timedelta(days=i)
            if i in (2, 1):
                rec(t, "RestingHeartRate", 91, "count/min", "A 旅行表")
                rec(t, "BodyMass", 89, "kg", "A 旅行表")
                rec(t, "", "HKCategoryValueSleepAnalysisAsleepCore", who="A 旅行表", hours=3)
            rec(t, "RestingHeartRate", 60 + i % 3, "count/min")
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

    p.set_default_timeout(12000)
    v = dict(browser=browser.version, errors=errors, blocked=blocked)

    def menu(name):
        p.get_by_role("button", name="菜单 · ").first.click()
        p.get_by_test_id("stPopoverBody").get_by_role("button", name=name, exact=True).click()
        settle(p)

    def optional(n):
        btn = p.get_by_role("button", name=n, exact=True)
        if btn.count():
            btn.first.click()
            settle(p)
            return True
        return False

    try:
        nav("overview")
        snap("00-empty")
        button("导入与同步")
        settle(p)
        upload(a, "01-import")
        menu("总览")
        snap("02-sports")
        v["link"] = optional("查看本周运动")
        if not v["link"]:
            menu("训练")
            radio("运动记录")
            settle(p)
            radio("本周")
        snap("03-workouts")
        menu("设置")
        radio("导入与同步")
        settle(p)
        upload(a, "04-repeat")
        upload(c, "05-unknown")
        upload(b, "06-body")
        p.get_by_role("textbox", name="手机增量同步目录（JSON/JSONL）").fill(str(sync))
        for i in [1, 2]:
            button("扫描增量数据")
            settle(p)
            snap("07-sync-" + str(i))
        menu("总览")
        snap("08-mixed")
        button("查看静息心率")
        snap("09-heart")
        p.get_by_role("combobox", name="记录来源").click()
        p.get_by_role("option", name="A 旅行表", exact=True).click()
        snap("10-other")
        v["original"] = optional("返回总览卡片")
        if not v["original"]:
            menu("总览")
        snap("11-back")
        button("查看静息心率")
        snap("12-main")
        if not optional("返回总览卡片"):
            menu("总览")
        button("开始训练")
        c = BrowserCheck(p, db, dir)

        def train_snap(name):
            p.wait_for_timeout(350)
            (dir / f"{name}.txt").write_text(c.frame.locator("#app").inner_text())
            p.screenshot(path=dir / f"{name}.png")

        c.wait(lambda: c.testid("strength-home").is_visible())
        train_snap("start")
        c.testid("start-training").click()
        c.wait(lambda: c.testid("add-exercises").first.is_visible())
        train_snap("empty")
        c.testid("add-exercises").first.click()
        c.testid("catalog-search").fill("杠铃卧推")
        c.wait(lambda: c.frame.locator(".catalog-card").count() == 1)
        train_snap("query")
        c.frame.locator(".catalog-card").get_by_role("button", name="添加", exact=True).click()
        c.wait(lambda: c.frame.locator(".exercise-card").count() == 1)
        s = c.active()
        assert len(s["exercises"]) == len(s["sets"]) == 1
        row = s["sets"][0]
        assert row["completion_state"] == "draft" and row["reps"] == None
        uid = row["set_uuid"]
        iid = s["exercises"][0]["id"]
        train_snap("draft")
        c.fill_row(uid, load="32.5", quantity="8")
        c.complete_row(uid)
        c.wait(lambda: c.active()["completed_sets"] == 1, "one completed")
        train_snap("first")
        for rir in ("0", "2"):
            c.click("add-set", iid)
            sid = c.active()["sets"][-1]["set_uuid"]
            c.fill_row(sid, load="33.75", quantity="9", rir=rir)
            c.complete_row(sid)
            c.idle()

        def rows():
            return [
                [r["set_uuid"], r["reps"], r["rir"], str(r["load_value"]), r["ended_at"]]
                for r in c.active()["sets"]
            ]

        v["initial"] = rows()
        train_snap("three")
        assert [r[2] for r in rows()] == [None, 0, 2]
        c.click("set-menu", uid)
        c.click("edit-completed", uid)
        c.row(uid).locator('[data-field="reps"]').fill("10")
        c.complete_row(uid)
        v["corrected"] = rows()
        assert (
            v["corrected"][0][1] == 10
            and v["initial"][0][4] == v["corrected"][0][4]
            and len(v["corrected"]) == 3
        )
        train_snap("corrected")
        c.click("open-finish")
        c.click("confirm-end")
        c.wait(lambda: c.testid("training-detail").is_visible())
        train_snap("finished")
        v["completed"] = True
        with sqlite3.connect("file:" + str(db) + "?mode=ro", uri=True) as con:
            con.row_factory = sqlite3.Row
            v["rows"] = [
                dict(row)
                for row in con.execute(
                    "SELECT set_uuid,revision,reps,rir,load_value,load_unit,ended_at,completion_state FROM strength_set ORDER BY id"
                )
            ]
            v["events"] = [
                dict(row)
                for row in con.execute(
                    "SELECT event_id,entity_id,base_revision,action,status,occurred_at,recorded_at FROM training_event ORDER BY recorded_at"
                )
            ]
            v["batches"] = [
                dict(row)
                for row in con.execute(
                    "SELECT id,records_seen,records_inserted,records_skipped,status FROM import_batch ORDER BY id"
                )
            ]
            v["sessions"] = [
                dict(row)
                for row in con.execute(
                    "SELECT session_status,revision,started_at,ended_at FROM strength_session"
                )
            ]
            v["rhr"] = [
                dict(row)
                for row in con.execute(
                    "SELECT id,local_date,raw_value,raw_unit,source_name,device,start_utc FROM health_sample WHERE canonical_type='resting_heart_rate_bpm' ORDER BY local_date"
                )
            ]
            v["workouts"] = [
                dict(row)
                for row in con.execute(
                    "SELECT id,activity_type,duration_seconds,source_name,start_utc,end_utc FROM workout ORDER BY start_utc"
                )
            ]
        v["passed"] = (
            not errors
            and not blocked
            and v["link"]
            and v["original"]
            and v["sessions"][0]["session_status"] == "completed"
            and [row["reps"] for row in v["rows"]] == [10, 9, 9]
            and [row["rir"] for row in v["rows"]] == [None, 0, 2]
            and [float(row["load_value"]) for row in v["rows"]] == [32.5, 33.75, 33.75]
            and [
                x["counts"]["health_sample"]
                for x in states
                if x["label"].startswith(("06-", "07-"))
            ]
            == [85, 86, 86]
            and all(x["counts"]["analysis_run"] == x["counts"]["workflow_run"] == 0 for x in states)
            and all(
                q in (dir / (k + ".txt")).read_text()
                for k, q in [
                    ("02-sports", "本周已记录 2 次运动，共 75 分钟"),
                    ("03-workouts", "75.0 分钟"),
                    ("04-repeat", "此前已导入"),
                    ("05-unknown", "暂不支持 1 条"),
                    ("08-mixed", "61.0 bpm"),
                    ("09-heart", "Z 主手表"),
                    ("10-other", "91.0 bpm"),
                    ("11-back", "61.0 bpm"),
                    ("12-main", "Z 主手表"),
                ]
            )
        )
        assert v["passed"], v.keys()
    finally:
        (dir / "receipt.json").write_text(json.dumps(v, ensure_ascii=False, indent=2))
        p.screenshot(path=dir / "last.png")
        (dir / "last.txt").write_text(p.locator("body").inner_text())
        browser.close()
