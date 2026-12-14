"""Browser acceptance for theme changes, exact source revisions and calendar changes."""

import json
import os
import sqlite3
import sys
from pathlib import Path

from calendar_app import SUNDAY, isolated_app
from judge import ratio
from playwright.sync_api import sync_playwright

root = Path(os.environ["ROOT"])
directory = Path(__file__).resolve().parent / sys.argv[1]
directory.mkdir()
db = directory / ".local/healthzip.sqlite3"
errors, blocked, colors, states = [], [], {}, {}
measure = """
figure => {
 const first = figure.querySelector('svg.main-svg')
 const main = getComputedStyle(first)
 const bg = figure.querySelector('.bglayer .bg')
 const pick = (sel, style) => [...new Set([...figure.querySelectorAll(sel)].map(el=>getComputedStyle(el)[style]))]
 const delta = document.querySelector('[data-testid=stMetricDelta]')
 return {paper:main.backgroundColor, plot:bg?getComputedStyle(bg).fill:main.backgroundColor,
  labels:pick('.ytick text,.xtick text,.legend text', 'fill'),
  marks:pick('.point path,.scatterlayer .point','fill'),lines:pick('.js-line','stroke'),
  grid:pick('.gridlayer path','stroke'), hover:pick('.hoverlayer text','fill'),
  hover_bg:pick('.hoverlayer path','fill'),
  delta:delta?[getComputedStyle(delta).backgroundColor,getComputedStyle(delta.querySelector('p')).color]:null,
  glass:getComputedStyle(document.querySelector('.st-key-app_header')).backdropFilter,
  css:document.querySelector('[data-hz-theme]').dataset.hzTheme,
  data:figure.querySelector('.js-plotly-plot').data.map(t=>[t.x,t.y]),
  dimensions:[innerWidth,document.documentElement.scrollWidth]}
}
"""


def settle():
    page.wait_for_timeout(500)
    page.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=18000)
    page.wait_for_timeout(500)
    assert not page.get_by_test_id("stException").count()


def record(name):
    settle()
    page.get_by_test_id("stMain").evaluate("x=>x.scrollTop=0")
    page.wait_for_timeout(210)
    text = page.locator("body").inner_text()
    (directory / f"{name}.txt").write_text(text)
    page.screenshot(path=directory / f"{name}.png")
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        states[name] = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ["health_sample", "analysis_run", "workflow_run", "source_revision"]
        }
    print(name, text[:200].replace("\n", " "), flush=True)
    return text


def press(name):
    page.get_by_role("button", name=name, exact=True).first.click()
    settle()


def radio(name):
    page.get_by_role("radio", name=name, exact=True).locator(
        "xpath=ancestor::label[1]"
    ).first.click()
    settle()


def upload(name):
    page.locator("input[type=file]").set_input_files(str(directory.parent / name))
    settle()
    press("流式导入")


def appearance(choice):
    press("外观")
    popup = page.get_by_test_id("stPopoverBody")
    if choice == "减少透明度":
        popup.get_by_text(choice, exact=True).click()
        settle()
    else:
        radio(choice)
    page.keyboard.press("Escape")
    settle()


def sample(name, *, hover=False):
    settle()
    el = page.get_by_test_id("stPlotlyChart").first
    el.wait_for()
    el.evaluate("x=>x.scrollIntoView({block:'center'})")
    page.wait_for_timeout(270)
    if hover:
        box = el.locator(".point").first.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_timeout(420)
    item = el.evaluate(measure)
    colors[name] = item
    page.screenshot(path=directory / f"{name}.png")
    print(name, item, flush=True)
    if item["paper"].startswith("rgb("):
        item["contrast"] = {
            "labels": [ratio(c, item["paper"]) for c in item["labels"]],
            "marks": [ratio(c, item["plot"]) for c in item["marks"]],
            "delta": ratio(*item["delta"]) if item["delta"] else None,
            "hover": [ratio(c, item["hover_bg"][0]) for c in item["hover"]]
            if item["hover_bg"]
            else [],
        }
    page.mouse.move(2, 2)


with isolated_app(root, directory) as base, sync_playwright() as api:
    browser = api.chromium.launch(
        executable_path=os.environ["CHROME"], args=["--no-sandbox", "--disable-dev-shm-usage"]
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
    page = ctx.new_page()
    page.clock.install(time=SUNDAY)
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.set_default_timeout(14000)
    try:
        page.goto(base + "/?workspace=overview")
        press("导入与同步")
        upload("stagger1/body.zip")
        page.goto(base + "/?workspace=overview")
        page.get_by_text("64.0 bpm", exact=True).first.wait_for()
        sample("system-light", hover=True)
        page.emulate_media(color_scheme="dark")
        sample("system-dark", hover=True)
        appearance("浅色")
        sample("manual-light")
        appearance("深色")
        page.emulate_media(color_scheme="light")
        sample("manual-dark")
        appearance("减少透明度")
        sample("solid")
        appearance("减少透明度")
        appearance("跟随系统")
        page.emulate_media(contrast="more")
        sample("contrast")
        page.emulate_media(contrast="no-preference")
        style = page.add_style_tag(
            content="*{backdrop-filter:none!important;-webkit-backdrop-filter:none!important}"
        )
        sample("no-filter")
        style.evaluate("x=>x.remove()")
        page.emulate_media(forced_colors="active")
        sample("forced")
        page.emulate_media(forced_colors="none")
        press("查看静息心率")
        record("card")
        sample("detail")
        page.reload()
        page.locator("footer.app-footer").wait_for()
        record("reload")
        page.get_by_role("combobox", name="记录来源").click()
        page.get_by_role("option", name="A 旅行表", exact=True).click()
        record("other")
        page.reload()
        page.locator("footer.app-footer").wait_for()
        record("reload-other")
        if page.get_by_role("button", name="返回总览卡片").count():
            press("返回总览卡片")
        else:
            page.goto(base + "/?workspace=overview")
        radio("本月")
        record("month")
        press("查看静息心率")
        record("month-card")
        if page.get_by_role("button", name="返回总览卡片").count():
            press("返回总览卡片")
        else:
            page.goto(base + "/?workspace=overview")
        record("month-back")
        press("查看静息心率")
        with sqlite3.connect(db) as con:
            # Simulate concurrent, committed source revision in this disposable database.
            before = con.execute("SELECT max(revision_id) FROM source_revision").fetchone()[0]
            con.execute(
                "UPDATE health_sample SET record_status='deleted' WHERE canonical_type='resting_heart_rate_bpm' AND source_name='Z 主手表'"
            )
            # Only the app runs under the test clock. Align the external writer
            # with its last committed batch rather than the machine date.
            at = con.execute(
                "SELECT max(available_at) FROM source_revision WHERE revision_id<=?", (before,)
            ).fetchone()[0]
            con.execute(
                "UPDATE source_revision SET available_at=? WHERE revision_id>?", (at, before)
            )
        page.reload()
        page.get_by_role("heading", name="心率").first.wait_for()
        record("source-removed")
        page.goto(base + "/?workspace=settings")
        radio("导入与同步")
        page.get_by_role("textbox", name="分析时区").fill("America/Los_Angeles")
        press("保存工作区设置")
        record("timezone-settings")
        page.get_by_role("button", name="菜单 · ").first.click()
        page.get_by_test_id("stPopoverBody").get_by_role("button", name="总览", exact=True).click()
        record("timezone-home")
        press("查看静息心率")
        record("timezone-card")
        page.goto(base + "/?workspace=settings")
        radio("导入与同步")
        upload("run1/body.zip")
        page.goto(base + "/?workspace=overview")
        page.locator("footer.app-footer").wait_for()
        sample("delta")
        record("mixed")
        press("查看静息心率")
        sample("multi-source")
    finally:
        page.screenshot(path=directory / "last.png")
        (directory / "last.txt").write_text(page.locator("body").inner_text())
        (directory / "modes.json").write_text(
            json.dumps(
                dict(errors=errors, blocked=blocked, colors=colors, states=states),
                ensure_ascii=False,
                indent=2,
            )
        )
        browser.close()
