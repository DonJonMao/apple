"""Browser I. Run from the candidate root with prepared evidence and a new output folder."""

import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from xml.etree.ElementTree import SubElement, fromstring, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from playwright.sync_api import sync_playwright

root = Path.cwd()
desktop = "--desktop" in sys.argv[2:]
out = Path(sys.argv[1]).resolve()
out.mkdir()
sys.path[:0] = [str(out.parent), str(out.parent / "Cdriver")]
import calendar_app  # noqa: E402
from replay import archive  # noqa: E402

calendar_app.SUNDAY = datetime.fromisoformat("2026-12-14T17:00:00+08:00")
db = out / ".local/healthzip.sqlite3"
original = archive(out, "weekend.zip")
revision = archive(out, "correction.zip", 1)
with ZipFile(revision) as z:
    doc = fromstring(z.read("apple_health_export/导出.xml"))
SubElement(
    doc.find("Workout"),
    "WorkoutEvent",
    type="HKWorkoutEventTypeResume",
    date="2026-12-13 09:31:00 +0800",
)
additional = out / "added-event.zip"
with ZipFile(additional, "w", ZIP_DEFLATED) as z:
    z.writestr("apple_health_export/导出.xml", tostring(doc, encoding="utf-8"))
events, errors, blocked = [], [], []


def digest(value):
    return hashlib.sha256(value).hexdigest()


def observe():
    with sqlite3.connect("file:" + str(db) + "?mode=ro", uri=True) as con:
        counts = {
            name: con.execute("SELECT count(*) FROM " + name).fetchone()[0]
            for name in (
                "import_batch",
                "health_sample",
                "cycle_event",
                "workout",
                "workout_statistic",
                "workout_event",
                "source_revision",
                "joint_period_report",
            )
        }
        weight = con.execute(
            "SELECT local_datetime,source_name,normalized_value,record_status FROM health_sample "
            "WHERE canonical_type='body_mass_kg' ORDER BY start_utc,normalized_value"
        ).fetchall()
        reports = [
            {"id": row[0], "issued": row[1], "markdown": digest(row[2]), "payload": digest(row[3])}
            for row in con.execute(
                "SELECT report_id,created_at,cast(markdown AS blob),cast(payload_json AS blob) "
                "FROM joint_period_report ORDER BY created_at"
            )
        ]
        return dict(counts=counts, weight=weight, reports=reports)


def settle():
    page.wait_for_timeout(315)
    page.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)
    page.wait_for_timeout(185)
    assert page.get_by_test_id("stException").count() == 0


def snap(label, *, top=False, near=None):
    settle()
    if top:
        page.get_by_test_id("stMain").evaluate("el=>el.scrollTop=0")
    if near:
        page.get_by_text(near, exact=True).first.evaluate("el=>el.scrollIntoView({block:'center'})")
    page.wait_for_timeout(190)
    read = page.locator("body").inner_text()
    page.screenshot(path=out / f"{label}.png")
    (out / f"{label}.txt").write_text(read)
    events.append(
        {
            "label": label,
            "visible": page.evaluate("""()=>Array.from(document.querySelectorAll('p,h2,h3,[data-testid=stMetricValue]')).filter(e=>{
      let b=e.getBoundingClientRect();return b.top>=0&&b.width&&b.bottom<=innerHeight}).map(e=>e.innerText)"""),
            "dims": page.get_by_test_id("stMain").evaluate(
                "e=>[innerWidth,e.clientWidth,e.scrollWidth,e.scrollTop]"
            ),
            **observe(),
        }
    )
    (out / "steps.json").write_text(
        json.dumps(
            dict(browser=browser.version, steps=events, errors=errors, blocked=blocked),
            ensure_ascii=False,
            indent=2,
        )
    )
    print(label, events[-1]["counts"], read.replace("\n", " ")[:240], flush=True)


def button(name):
    page.get_by_role("button", name=name, exact=True).first.click()
    settle()


def radio(name):
    page.get_by_role("radio", name=name, exact=True).locator(
        "xpath=ancestor::label[1]"
    ).first.click()
    settle()


def tick(name):
    page.get_by_text(name, exact=True).first.click()
    settle()


def menu(name):
    if desktop:
        radio(name)
        return
    page.get_by_role("button", name="菜单 · ").first.click()
    page.get_by_test_id("stPopoverBody").get_by_role("button", name=name, exact=True).first.click()
    settle()


def upload(path, label, *, change=False):
    if path:
        page.locator("input[type=file]").set_input_files(str(path))
        settle()
    if change:
        tick("保留周期数据导入（可选）")
    button("流式导入")
    snap(label, near="流式导入")


def custom():
    radio("自定义")
    if not page.get_by_text("使用上述日期范围", exact=True).first.is_visible():
        page.locator("summary").filter(has_text="自定义范围").first.click()
        settle()
    date = page.get_by_test_id("stDateInput").first
    for field, segment, text in [
        ("start", "day", "12"),
        ("start", "month", "12"),
        ("end", "day", "13"),
    ]:
        date.locator(f'[data-range-field="{field}"] [data-type="{segment}"]').click()
        page.keyboard.type(text, delay=75)
        page.wait_for_timeout(190)
    page.keyboard.press("Tab")
    settle()
    if not page.get_by_role("checkbox", name="使用上述日期范围").first.is_checked():
        tick("使用上述日期范围")
    page.locator("summary").filter(has_text="自定义范围").first.click()
    settle()


def topic(name):
    button("切换主题或指标")
    page.get_by_role("combobox", name="身体主题", exact=True).click()
    page.get_by_role("option", name=name, exact=True).click()
    settle()
    page.keyboard.press("Escape")
    settle()


def download(button_name, label):
    btn = page.get_by_role("button", name=button_name, exact=True).first
    btn.wait_for(timeout=70000)
    with page.expect_download(timeout=20000) as task:
        btn.click()
    task.value.save_as(out / (label + ".md"))
    return digest((out / (label + ".md")).read_bytes())


def report(label):
    if page.get_by_role("button", name="生成 2026-12 月报").count() == 0:
        if not page.get_by_role("radio", name="本月", exact=True).count():
            button("复盘")
        if not page.get_by_text("本月", exact=True).first.is_visible():
            tick("报告设置")
        radio("本月")
    before = len(observe()["reports"])
    button("生成 2026-12 月报")
    for _ in range(120):
        if len(observe()["reports"]) > before:
            break
        page.wait_for_timeout(500)
    assert len(observe()["reports"]) > before
    page.wait_for_timeout(1500)
    result = download("下载身体与力量联合报告", label)
    snap(label, top=True)
    assert result == events[-1]["reports"][-1]["markdown"]
    return result


with calendar_app.isolated_app(root, out) as base, sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.environ["CHROME"],
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    context = browser.new_context(
        viewport={"width": 1440, "height": 900} if desktop else {"width": 390, "height": 844},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        color_scheme="light",
    )
    context.route(
        "http**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith(base + "/")
            else (blocked.append(route.request.resource_type), route.abort())
        ),
    )
    page = context.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.clock.install(time=calendar_app.SUNDAY)
    page.set_default_timeout(7800)
    try:
        page.goto(base + "/")
        page.locator("footer.app-footer").wait_for(timeout=32000)
        snap("01-overview", top=True)
        button("导入与同步")
        upload(original, "02-import")
        menu("总览")
        radio("本月")
        snap("03-month", top=True)
        snap("04-month-weight", near="查看体重")
        button("查看体重")
        snap("05-weight-card", top=True)
        custom()
        snap("06-custom-weight", top=True)
        snap("07-custom-weight-chart", near="原始明细")
        page.locator("summary").filter(has_text="自定义范围").first.click()
        settle()
        replay = "按当时已知资料回放"
        if page.get_by_text(replay, exact=True).count():
            tick(replay)
            snap("08-replay", top=True)
            tick(replay)
        page.locator("summary").filter(has_text="自定义范围").first.click()
        settle()
        topic("活动与行动能力")
        snap("09-activity", top=True)
        if page.get_by_text("手机", exact=True).count():
            snap("10-phone", near="手机")
        topic("睡眠")
        snap("11-sleep", top=True)
        menu("训练")
        radio("运动记录")
        snap("12-workout", top=True)
        menu("复盘")
        snap("13-week", top=True)
        radio("本月")
        snap("14-month-settings", top=True)
        old = report("15-old")
        menu("总览")
        button("导入与同步")
        upload(original, "16-cycle", change=True)
        upload(None, "17-cycle-again")
        upload(None, "18-off", change=True)
        upload(revision, "19-pending", change=True)
        if page.get_by_role("button", name="核对体重记录").count():
            button("核对体重记录")
            snap("20-options", top=True)
            page.get_by_role("radio", name="按 80 kg").first.locator(
                "xpath=ancestor::label[1]"
            ).click()
            settle()
            button("确认体重选择")
            snap("21-revised", top=True)
        menu("总览")
        button("导入与同步")
        upload(additional, "22-added-event")
        upload(None, "23-added-event-again")
        menu("复盘")
        tick("已保存的复盘")
        button("打开这份复盘")
        same = download("下载这份复盘", "24-reopened")
        snap("24-reopened", top=True)
        assert same == old
        button("返回当前周期复盘")
        latest = report("25-new")
        assert (
            latest != old
            and events[-1]["reports"][0]
            == next(x for x in events if x["label"] == "15-old")["reports"][0]
        )
        assert not errors
    except Exception:
        page.screenshot(path=out / "driver-stop.png")
        (out / "driver-stop.txt").write_text(page.locator("body").inner_text())
        raise
    finally:
        browser.close()
