"""Supplementary navigation comparisons with larger text and phone touch simulation."""

import json
import os
import sqlite3
import sys
from pathlib import Path

from calendar_app import SUNDAY, isolated_app
from playwright.sync_api import sync_playwright

root = Path(os.environ["ROOT"])
out = Path(sys.argv[1]).resolve()
out.mkdir()
db = out / ".local/healthzip.sqlite3"
archive = Path(__file__).parent / "before/stagger1/body.zip"
blocked, errors, views = [], [], []


def settle(p):
    p.wait_for_timeout(550)
    p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=30000)
    p.wait_for_timeout(380)


def snap(p, scenario):
    settle(p)
    main = p.get_by_test_id("stMain")
    main.evaluate("e=>e.scrollTop=0")
    p.wait_for_timeout(210)
    box = p.evaluate("""() => {
      const main=document.querySelector('[data-testid=stMain]');
      const key='[data-testid=stMetricValue],[data-testid=stMetricDelta],[data-testid=stButton] button,[data-testid=stButton] button p,[data-testid=stButton] button [data-testid=stMarkdownContainer],.st-key-calendar_fact';
      const targets=[...main.querySelectorAll(key)].filter(e=>e.offsetWidth>0);
      return {width:innerWidth, rootFont:getComputedStyle(document.documentElement).fontSize,mainWidth:main.scrollWidth,docWidth:document.documentElement.scrollWidth,
        outside:targets.filter(t => t.getBoundingClientRect().left<0 || t.getBoundingClientRect().right>innerWidth+1).map(el=>el.innerText),
        textOverflow:targets.filter(t=> t.scrollWidth>t.clientWidth+2 || t.scrollHeight>t.clientHeight+2).map(el=>el.innerText)}
    }""")
    p.screenshot(path=out / f"{scenario}.png")
    views.append({"scenario": scenario, **box})
    print(views[-1], flush=True)


with isolated_app(root, out) as base, sync_playwright() as api:
    browser = api.chromium.launch(
        executable_path=os.environ["CHROME"], args=["--no-sandbox", "--disable-dev-shm-usage"]
    )
    try:
        for i, (width, height, scale) in enumerate(
            [(390, 844, 100), (320, 844, 100), (320, 844, 150), (1440, 900, 100)]
        ):
            context = browser.new_context(
                viewport={"width": width, "height": height},
                locale="zh-CN",
                color_scheme="light",
                timezone_id="Asia/Shanghai",
                has_touch=width < 500,
            )
            context.route(
                "http**/*",
                lambda r: (
                    r.continue_()
                    if r.request.url.startswith(base + "/")
                    else (blocked.append(r.request.url), r.abort())
                ),
            )
            p = context.new_page()
            p.clock.install(time=SUNDAY)
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.goto(base + "/?workspace=overview")
            if not i:
                p.get_by_role("button", name="导入与同步", exact=True).click()
                p.locator("input[type=file]").set_input_files(str(archive))
                settle(p)
                p.get_by_role("button", name="流式导入", exact=True).click()
                settle(p)
                p.goto(base + "/?workspace=overview")
            btn = p.get_by_role("button", name="查看静息心率", exact=True)
            btn.wait_for()
            if scale != 100:
                p.add_style_tag(content="html:root{font-size:150%!important}")
            snap(p, f"overview-{width}-{scale}")
            btn.tap() if width < 500 else btn.click()
            p.get_by_role("heading", name="心率").first.wait_for()
            snap(p, f"detail-{width}-{scale}")
            p.get_by_text("原始明细", exact=True).first.scroll_into_view_if_needed()
            p.get_by_text("原始明细", exact=True).first.click()
            settle(p)
            assert p.get_by_test_id("stDataFrame").count()
            context.close()
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
            assert con.execute("SELECT count(*) FROM analysis_run").fetchone()[0] == 0
        assert all(
            not s["outside"]
            and not s["textOverflow"]
            and max(s["docWidth"], s["mainWidth"]) <= s["width"]
            for s in views
        )
        assert not errors and not blocked and len(views) == 8
    finally:
        (out / "sizes.json").write_text(
            json.dumps(
                dict(views=views, errors=errors, blocked=blocked), ensure_ascii=False, indent=2
            )
        )
        browser.close()
