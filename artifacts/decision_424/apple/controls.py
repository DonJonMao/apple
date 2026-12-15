"""Read computed widget pixels and colors in a real app, retaining before/after screenshots."""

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
from replay import Repository, archive, import_apple_zip  # noqa: E402

calendar_app.SUNDAY = datetime.fromisoformat("2026-12-14T17:00:00+08:00")
db = out / ".local/healthzip.sqlite3"
repo = Repository(db)
import_apple_zip(archive(out, "measures.zip"), repo)
# This test fixture represents a late Dec 14 morning import, before the simulated 17:00 query.
repo.conn.execute("UPDATE source_revision SET available_at='2026-12-14T02:00:00Z'")
repo.conn.commit()
repo.close()
colors = """(el,pseudo)=>{
  const rgb=x=>x.match(/[0-9.]+/g)?.map(Number)||[0,0,0,0], blend=(p,q)=>q.slice(0,3).map((v,i)=>v*(q[3]??1)+p[i]*(1-(q[3]??1))),
    lum=x=>x.reduce((s,v,i)=>s+[.2126,.7152,.0722][i]*(v<=10.31475?v/3294.6:Math.pow((v/255+.055)/1.055,2.4)),0),
    ratio=(f,b)=>+((Math.max(lum(f),lum(b))+.05)/(Math.min(lum(f),lum(b))+.05)).toFixed(2);
  let layers=[],opacity=1, css=getComputedStyle(el,pseudo),node=el,box=el.getBoundingClientRect();
  while(node){
    let c=getComputedStyle(node);
    opacity*=+c.opacity;
    if((rgb(c.backgroundColor)[3]??1)>0) layers.push(c.backgroundColor);
    if((rgb(c.backgroundColor)[3]??1)==1)break;
    node=node.parentElement;
  }
  let bg=layers.slice().reverse().map(rgb).reduce(blend,[255,255,255]);
  const over=getComputedStyle(el,'::before');
  if(over.content!=='none' && over.backgroundColor!=='rgba(0, 0, 0, 0)') bg=blend(bg,rgb(over.backgroundColor));
  const fg=rgb(css.webkitTextFillColor||css.color);fg[3]=(fg[3]??1)*opacity*(pseudo?+css.opacity:1);
  let ink=blend(bg,fg);
  return {color:css.color,fill:css.webkitTextFillColor, opacity, layers,bg,ink,ratio:ratio(ink,bg),font:css.fontSize,
          border:css.borderTopColor,borderRatio:parseFloat(css.borderTopWidth)>0?ratio(blend(bg,rgb(css.borderTopColor)),bg):null,
          outline:css.outline,dimensions:[box.x,box.y,box.width,box.height],
          visible:box.width>0&&box.height>0&&box.right<=innerWidth+.2&&box.left>=-.2&&box.top>=-.2&&box.bottom<=innerHeight+.2};
}"""
log, errors = [], []


def settle():
    p.wait_for_timeout(305)
    p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=20000)
    p.wait_for_timeout(190)
    assert not p.get_by_test_id("stException").count()


def visit(path):
    p.goto(base + "/?workspace=" + path)
    p.locator("footer.app-footer").wait_for(timeout=30000)
    settle()


def radio(name):
    p.get_by_role("radio", name=name, exact=True).locator("xpath=ancestor::label[1]").first.click()
    settle()


def capture(label):
    p.wait_for_timeout(140)
    p.screenshot(path=out / f"{label}.png")
    (out / f"{label}.txt").write_text(p.locator("body").inner_text())
    record = {
        "label": label,
        "viewport": p.viewport_size,
        "main": p.get_by_test_id("stMain").evaluate(
            "e=>[e.clientWidth,e.scrollWidth,e.scrollTop,getComputedStyle(document.documentElement).fontSize]"
        ),
    }
    log.append(record)
    save()


def save():
    (out / "controls.json").write_text(
        json.dumps(
            {"engine": browser.version, "log": log, "errors": errors}, ensure_ascii=False, indent=2
        )
    )


def read(label, selector, pseudo=None):
    item = p.locator(selector).first
    item.scroll_into_view_if_needed()
    p.wait_for_timeout(125)
    details = item.evaluate(colors, pseudo)
    log.append(dict(state=label, **details))
    print(
        label,
        details["ratio"],
        details["borderRatio"],
        details["dimensions"],
        details["visible"],
        flush=True,
    )
    save()


def open_custom():
    if not p.locator(number).first.is_visible():
        p.locator("summary").filter(has_text="自定义范围").first.click()
        settle()


def controls(prefix):
    p.mouse.move(1, 1)
    p.wait_for_timeout(250)
    read(prefix + "-expander", "summary p")
    read(prefix + "-date", date)
    read(prefix + "-number", number)
    read(prefix + "-date-border", "[data-testid=stDateInputField]")
    read(prefix + "-number-border", "[data-testid=stNumberInputContainer]")
    read(prefix + "-decrement", "[data-testid=stNumberInputStepDown]")
    read(prefix + "-increment", "[data-testid=stNumberInputStepUp]")
    read(prefix + "-placeholder", 'input[aria-label="记录来源"]', "::placeholder")


def viewports(label):
    for width, size in [(390, 100), (1440, 100), (320, 100), (390, 150), (320, 150)]:
        p.set_viewport_size(dict(width=width, height=900 if width > 600 else 844))
        style = p.add_style_tag(content="html{font-size:150%!important}") if size == 150 else None
        p.get_by_test_id("stMain").evaluate("el=>el.scrollTop=0")
        p.wait_for_timeout(250)
        capture(f"{label}-{width}-{size}")
        if style:
            assert log[-1]["main"][-1] == "24px"
            style.evaluate("el=>el.remove()")
    p.set_viewport_size(dict(width=390, height=844))

    p.wait_for_timeout(260)


def report_links():
    visit("review")
    radio("本月")
    p.get_by_role("button", name="生成 2026-12 月报", exact=True).first.click()
    anchor = "[data-testid=stLinkButton] a"
    link = p.locator(anchor).filter(has_text="打开这份冻结报告的链接").first
    link.wait_for(state="visible", timeout=50000)
    settle()
    assert link.get_attribute("href") and "report=" in link.get_attribute("href")
    for mode in ("light", "dark"):
        p.emulate_media(color_scheme=mode)
        p.mouse.move(2, 2)
        link.evaluate("e=>e.scrollIntoView({block:'center'})")
        p.wait_for_timeout(350)
        for action in ("normal", "hover", "focus"):
            if action == "hover":
                link.hover()
            elif action == "focus":
                p.mouse.move(2, 2)
                link.focus()
                p.keyboard.press("Tab")
                p.keyboard.press("Shift+Tab")
                assert link.evaluate("e=>e===document.activeElement && e.matches(':focus-visible')")
            key = "link-" + mode + "-" + action
            read(key + "-border", anchor)
            read(key, anchor + " p")
            capture(key)
        p.keyboard.press("Tab")
    assert not errors
    links = {item["state"]: item for item in log if "state" in item}
    assert len(links) == 12
    assert all(v["ratio"] >= 4.5 for k, v in links.items() if not k.endswith("-border"))
    assert all(
        v["borderRatio"] >= 3 and v["dimensions"][3] >= 44
        for k, v in links.items()
        if k.endswith("-border")
    )
    assert all("solid" in v["outline"] for k, v in links.items() if k.endswith("focus-border"))


date = "[data-range-field=start] [data-type=year]"
number = "[data-testid=stNumberInputField]"
with calendar_app.isolated_app(Path.cwd(), out) as base, sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.environ["CHROME"],
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
    )
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844},
        color_scheme="light",
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        reduced_motion="reduce",
    )
    ctx.route(
        "http**/*",
        lambda rt: rt.continue_() if rt.request.url.startswith(base + "/") else rt.abort(),
    )
    p = ctx.new_page()
    p.on("pageerror", lambda exc: errors.append(str(exc)))
    p.set_default_timeout(5200)
    p.clock.install(time=calendar_app.SUNDAY)

    try:
        if "--links" in sys.argv:
            report_links()
            sys.exit(0)
        visit("overview")
        radio("本月")
        viewports("overview")
        visit("weight")
        radio("本月")
        viewports("weight")
        radio("自定义")
        p.locator("summary").filter(has_text="自定义范围").first.click()
        settle()
        viewports("custom")
        controls("light")
        p.locator("summary").first.hover()
        read("light-hover", "summary p")
        p.locator(date).click()
        p.keyboard.press("ArrowRight")
        read("light-focus", "[role=spinbutton]:focus")
        capture("date-focus")
        p.get_by_test_id("stDateInputCalendarButton").click()
        p.wait_for_timeout(200)
        cal = "[data-testid=stDateInputCalendar] "
        read("calendar-ordinary", cal + "[role=button]:not([data-selected]):not([data-disabled])")
        read("calendar-selected", cal + "[data-selection-start]")
        read("calendar-range", cal + "[data-selected]:not([data-selection-start])")
        read("calendar-disabled", cal + "[data-disabled]")
        read("calendar-quick", cal + "[data-testid=stDateInputQuickSelect]>div")
        capture("calendar")
        p.keyboard.press("Escape")
        p.locator(number).fill("0")
        read("number-invalid", number)
        capture("number-invalid")
        p.locator(number).fill("1")
        p.keyboard.press("Enter")
        settle()
        open_custom()
        read("decrement-disabled", "[data-testid=stNumberInputStepDown]")
        p.get_by_test_id("stNumberInputStepUp").click()
        settle()
        open_custom()
        read("increment-clicked", number)
        assert p.locator(number).input_value() == "2"
        p.locator(number).fill("30")
        p.keyboard.press("Enter")
        settle()
        open_custom()
        p.locator('input[aria-label="记录来源"]').click()
        p.wait_for_timeout(270)
        read("source-option", "[role=option]")
        capture("source")
        p.get_by_role("option", name="家用秤", exact=True).click()
        settle()
        read("source-selected", 'input[aria-label="记录来源"]')
        p.emulate_media(color_scheme="dark")
        p.wait_for_timeout(300)
        controls("dark")
        capture("system-dark")
        p.get_by_role("button", name="外观").first.click()
        radio("浅色")
        p.get_by_text("减少透明度", exact=True).first.click()
        settle()
        p.keyboard.press("Escape")
        read("solid-light", date)
        capture("solid-light")
        p.get_by_role("button", name="外观").first.click()
        radio("深色")
        p.keyboard.press("Escape")
        read("solid-dark", date)
        capture("solid-dark")
        p.emulate_media(color_scheme="light")
        visit("review")
        p.mouse.move(1, 1)
        p.wait_for_timeout(250)
        read("week-title", "summary p")
        read("week-empty", "[data-testid=stDateInputField] [data-type=year]")
        capture("week")
        radio("本月")
        read("month-title", "summary p")
        read("month-number", "[data-testid=stDateInputField] [data-type=year]")
        capture("month")
    except Exception:
        capture("driver-stop")
        raise
    finally:
        browser.close()
