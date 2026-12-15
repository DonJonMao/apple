"""Secondary desktop check of no data, source switches, refresh and replay."""

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

out = Path(sys.argv[1]).resolve()
out.mkdir()
sys.path[:0] = [str(out.parent), str(out.parent / "Cdriver")]
import calendar_app  # noqa: E402
from replay import archive  # noqa: E402

calendar_app.SUNDAY = datetime.fromisoformat("2026-12-14T17:00:00+08:00")
archive_path = archive(out, "weekend.zip")
readings = {}


def settle():
    p.wait_for_timeout(320)
    p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=25000)
    p.wait_for_timeout(210)
    assert not p.get_by_test_id("stException").count()


def radio(name):
    p.get_by_role("radio", name=name, exact=True).locator("xpath=ancestor::label[1]").first.click()
    settle()


def choose(start, end):
    radio("自定义")
    summary = p.locator("summary").filter(has_text="自定义范围").first
    if not p.get_by_text("使用上述日期范围", exact=True).first.is_visible():
        summary.click()
        settle()
    d = p.get_by_test_id("stDateInput").first
    for field, segment, text in [
        ("start", "day", start),
        ("start", "month", "12"),
        ("end", "day", end),
    ]:
        d.locator(f'[data-range-field="{field}"] [data-type="{segment}"]').click()
        p.keyboard.type(text, delay=70)
        p.wait_for_timeout(150)
    p.keyboard.press("Tab")
    settle()
    if not p.get_by_role("checkbox", name="使用上述日期范围").first.is_checked():
        p.get_by_text("使用上述日期范围", exact=True).click()
        settle()


def snap(label):
    settle()
    text = p.locator("body").inner_text()
    p.screenshot(path=out / f"{label}.png")
    readings[label] = text
    (out / "refresh.json").write_text(json.dumps(readings, ensure_ascii=False, indent=2))
    print(label, text.replace("\n", " ")[-365:], flush=True)
    return text


with calendar_app.isolated_app(Path.cwd(), out) as base, sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.environ["CHROME"],
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    p = browser.new_page(
        viewport=dict(width=1440, height=900), timezone_id="Asia/Shanghai", color_scheme="light"
    )
    p.route(
        "http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort()
    )
    p.clock.install(time=calendar_app.SUNDAY)
    p.set_default_timeout(9000)
    p.goto(base + "/")
    p.locator("footer.app-footer").wait_for(timeout=30000)
    settle()
    p.get_by_role("button", name="导入与同步", exact=True).click()
    settle()
    p.locator("input[type=file]").set_input_files(str(archive_path))
    settle()
    p.get_by_role("button", name="流式导入", exact=True).first.click()
    settle()
    radio("身体")
    p.get_by_role("button", name="查看体重", exact=True).first.click()
    settle()
    choose("11", "11")
    assert "没有可见的有效称重记录" in snap("empty")
    # Close the custom range before typing the later day, as in the default UI.
    p.get_by_text("使用上述日期范围", exact=True).click()
    settle()
    choose("12", "13")
    assert "最近实测 82 kg" in snap("current")
    p.get_by_text("按当时已知资料回放", exact=True).click()
    assert "最近实测" not in snap("as-of")
    p.get_by_text("按当时已知资料回放", exact=True).click()
    assert "最近实测 82 kg" in snap("now")
    p.get_by_role("combobox", name="记录来源").click()
    p.get_by_role("option", name="旅行秤", exact=True).click()
    travel = snap("travel")
    assert "最近实测 74 kg" in travel and "最近实测 82 kg" not in travel
    p.reload()
    p.locator("footer.app-footer").wait_for(timeout=30000)
    settle()
    choose("12", "13")
    assert "最近实测 74 kg" in snap("refreshed")
    p.get_by_role("combobox", name="记录来源").click()
    p.get_by_role("option", name="家用秤", exact=True).click()
    assert "最近实测 82 kg" in snap("restored")
    browser.close()
