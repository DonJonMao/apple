"""Formal Settings, Training and Review screens. Use a fresh temporary workspace."""

import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from cases import digest, ledger, make, readback, write_json
from playwright.sync_api import sync_playwright

root = Path.cwd()
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True)
mode = sys.argv[2]
width = int(sys.argv[3])
work = Path(sys.argv[4]).resolve()
work.mkdir(parents=True)
db = work / ".local/healthzip.sqlite3"
if mode == "reopen":
    db.parent.mkdir()
    original = Path(sys.argv[5]).resolve() / ".local/healthzip.sqlite3"
    with (
        closing(sqlite3.connect(original.as_uri() + "?mode=ro", uri=True)) as old,
        closing(sqlite3.connect(db)) as new,
    ):
        old.backup(new)
sys.path.insert(
    0,
    os.environ.get(
        "CALENDAR_HELPERS", str(Path(__file__).resolve().parents[2] / "decision_423/nav")
    ),
)
calendar_app = __import__("calendar_app")

calendar_app.SUNDAY = datetime.fromisoformat("2026-12-15T17:00:00+08:00")
events = []
errors = []
blocked = []


def wait():
    p.wait_for_timeout(235)
    p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=60000)
    p.wait_for_timeout(185)
    assert not p.get_by_test_id("stException").count()


def photo(key, center=None, top=False):
    wait()
    if top:
        p.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
    if center:
        p.get_by_text(center, exact=True).first.evaluate("e=>e.scrollIntoView({block:'center'})")
    p.wait_for_timeout(250)
    p.screenshot(path=out / (key + ".png"), mask=[p.get_by_role("textbox", name="SQLite 路径")])
    read = p.locator("body").inner_text()
    assert not any(s in read for s in ("/home/", "/run/user/", str(work)))
    (out / (key + ".txt")).write_text(read)
    events.append(
        dict(
            name=key,
            dimensions=p.get_by_test_id("stMain").evaluate(
                "e=>[innerWidth,e.clientWidth,e.scrollWidth]"
            ),
            choice=p.get_by_role("radio", name="350 kcal", exact=True).is_checked()
            if p.get_by_role("radio", name="350 kcal", exact=True).count()
            else None,
            disabled=[
                el.is_disabled() for el in p.get_by_role("button", name="确认运动能量").all()
            ],
            **readback(db),
        )
    )
    write_json(
        out / "browser.json",
        dict(mode=mode, chromium=browser.version, steps=events, errors=errors, blocked=blocked),
    )
    print(key, events[-1]["revisions"], flush=True)


def button(label):
    p.get_by_role("button", name=label, exact=True).first.click()
    wait()


def radio(label):
    p.get_by_role("radio", name=label, exact=True).first.locator("xpath=ancestor::label[1]").click()
    wait()


def text(label):
    p.get_by_text(label, exact=True).first.click()
    wait()


def menu(label):
    if width >= 800:
        radio(label)
    else:
        p.get_by_role("button", name="菜单 · ").first.click()
        p.get_by_test_id("stPopoverBody").get_by_role(
            "button", name=label, exact=True
        ).first.click()
        wait()


def upload(name, **fields):
    f = make(work / (name + ".zip"), name, **fields)
    p.locator("input[type=file]").set_input_files(str(f))
    wait()
    button("流式导入")
    photo(name, "流式导入")


def download(button_name):
    btn = p.get_by_role("button", name=button_name, exact=True).first
    btn.wait_for(timeout=60000)
    with p.expect_download(timeout=30000) as task:
        btn.click()
    data = task.value.path().read_bytes()
    assert digest(data) == readback(db)["reports"][0]["markdown"]
    return digest(data)


def imported():
    button("导入与同步")
    upload("01-initial", energy=350, unit="kJ", weight=82, stat=350)
    upload("02-dispute", energy=350, weight=80, stat=350)
    button("核对体重记录")
    if mode != "fast":
        p.get_by_text("原始明细", exact=True).first.wait_for(timeout=40000)
        wait()
    p.get_by_role("radio", name="按 80 kg").first.locator("xpath=ancestor::label[1]").click()
    wait()
    button("确认体重选择")
    photo("03-weight", top=True)
    menu("总览")
    button("导入与同步")
    upload("04-reordered", energy=350, weight=80, stat=350, reverse=True)
    menu("身体")
    p.get_by_text("原始明细", exact=True).first.wait_for(timeout=40000)
    photo("04b-weight-after", top=True)
    menu("训练")
    radio("运动记录")
    photo("05-session", top=True)
    review = p.locator("summary").filter(has_text="核对能量").first
    if review.count():
        review.click()
        photo("06-choices", "本次采用哪个值？")
        assert events[-1]["disabled"] == [True]
        radio("350 kcal")
        photo("07-select", "确认运动能量")
        assert events[-1]["disabled"] == [False]
        button("确认运动能量")
        photo("08-confirmed", top=True)
        assert events[-1]["workout"][0]["energy"] == 350
        menu("总览")
        button("导入与同步")
        upload("09-rejected", energy=350, unit="kJ", stat=350, reverse=True)
        upload("10-new", energy=320, stat=350)
        if p.get_by_role("button", name="核对运动能量", exact=True).count():
            button("核对运动能量")
            photo("10b-date", top=True)
        else:
            menu("训练")
            radio("运动记录")
        review.click()
        photo("11-reopened", "本次采用哪个值？")
        assert events[-1]["disabled"] == [True]
        radio("自定义")
        setting = p.locator("summary").filter(has_text="自定义范围").first
        if not p.get_by_text("使用上述日期范围", exact=True).first.is_visible():
            setting.click()
            wait()
        if not p.get_by_role("checkbox", name="使用上述日期范围").first.is_checked():
            text("使用上述日期范围")
        text("按当时已知资料回放")
        setting.click()
        wait()
        if p.get_by_text("所选范围内没有运动记录可供查看。", exact=False).first.is_visible():
            photo("12a-earlier", top=True)
            assert not events[-1]["disabled"]
            setting.click()
            wait()
            date = p.get_by_test_id("stDateInput").first
            date.locator('[data-range-field="end"] [data-type="day"]').click()
            p.keyboard.type("15", delay=70)
            p.keyboard.press("Tab")
            wait()
            setting.click()
            wait()
        if not p.get_by_text(
            "这是当时的记录。请退出回放，按当前资料核对。", exact=True
        ).first.is_visible():
            raise AssertionError("historical mode did not become read only")
        if not p.get_by_text("350 kcal", exact=True).first.is_visible():
            review.click()
        photo("12-replay", "这是当时的记录。请退出回放，按当前资料核对。")
        assert not events[-1]["disabled"] and events[-1]["revisions"] == events[-2]["revisions"]
    if mode == "legacy":
        menu("复盘")
        if not p.get_by_text("本月", exact=True).first.is_visible():
            text("报告设置")
        radio("本月")
        button("生成 2026-12 月报")
        downloaded = download("下载身体与力量联合报告")
        photo("12-original", top=True)
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            write_json(
                out / "signed.json", dict(download=downloaded, ledger=ledger(conn), **readback(db))
            )


with calendar_app.isolated_app(root, work) as url, sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.environ["CHROME"],
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    context = browser.new_context(
        viewport={"width": width, "height": 844 if width < 800 else 900},
        timezone_id="Asia/Shanghai",
        locale="zh-CN",
        color_scheme="light",
    )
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
    p.clock.install(time=calendar_app.SUNDAY)
    p.set_default_timeout(11000)
    try:
        p.goto(url + "/")
        p.locator("footer.app-footer").wait_for(timeout=50000)
        wait()
        if mode == "reopen":
            menu("复盘")
            text("已保存的复盘")
            button("打开这份复盘")
            downloaded = download("下载这份复盘")
            photo("13-reopen", top=True)
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                write_json(
                    out / "signed.json",
                    dict(download=downloaded, ledger=ledger(conn), **readback(db)),
                )
            menu("训练")
            radio("运动记录")
            photo("14-migration", top=True)
        else:
            imported()
        assert not errors and not blocked
    except Exception:
        p.screenshot(path=work / "stop.png")
        (work / "stop.txt").write_text(p.locator("body").inner_text())
        raise
    finally:
        browser.close()
