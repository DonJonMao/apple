import json
import os
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright
from replay import OUT, Repository, archive, import_apple_zip
from strength_workbench_browser_check import isolated_app

with tempfile.TemporaryDirectory() as t, sync_playwright() as pw:
    folder = Path(t)
    repo = Repository(folder / ".local/healthzip.sqlite3")
    result = import_apple_zip(archive(folder, "a.zip"), repo)
    data = {"earliest": repo.one("SELECT min(available_at) FROM source_revision")[0]}
    repo.close()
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
        p.set_default_timeout(4500)

        def settle():
            p.wait_for_timeout(350)
            p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=16000)
            p.wait_for_timeout(180)

        for section in ["weight", "activity", "sleep"]:
            p.goto(base + "/?workspace=" + section)
            p.locator("footer.app-footer").wait_for(timeout=30000)
            settle()
            p.get_by_role("radio", name="自定义", exact=True).locator(
                "xpath=ancestor::label[1]"
            ).first.click()
            settle()
            p.get_by_text("自定义范围 · 最近 30 天", exact=True).first.click()
            settle()
            d = p.get_by_test_id("stDateInput")
            for field, part, val in [
                ("start", "day", "12"),
                ("start", "month", "12"),
                ("end", "day", "13"),
            ]:
                a = d.locator(f'[data-range-field="{field}"] [data-type="{part}"]')
                a.click()
                p.keyboard.type(val, delay=65)
                p.wait_for_timeout(150)
            p.keyboard.press("Tab")
            settle()
            print(d.inner_text(), flush=True)
            p.get_by_text("使用上述日期范围", exact=True).first.click()
            settle()
            p.evaluate("window.scrollTo(0,0)")
            settle()
            colors = d.locator('[data-range-field="start"] [data-type="year"]').evaluate("""el=>{
                let css=getComputedStyle(el), node=el, bg;
                while(node) {
                    bg=getComputedStyle(node).backgroundColor;
                    if(bg!=='rgba(0, 0, 0, 0)' && bg!=='transparent') break;
                    node=node.parentElement;
                }
                return {text:el.innerText,fg:css.color,fill:css.webkitTextFillColor,bg,size:css.fontSize};
            }""")
            data[section] = dict(
                value=d.inner_text(), text=p.locator("body").inner_text(), colors=colors
            )
            print(colors, flush=True)
            print(data[section]["text"][:290].replace("\n", " "), flush=True)
            (OUT / "dates.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
            p.screenshot(path=OUT / ("custom-" + section + ".png"))
        b.close()
