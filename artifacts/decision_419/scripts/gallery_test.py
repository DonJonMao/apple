"""Open the delivered HTML directly from disk, with no network access."""
import json
from pathlib import Path

import monthly_report_v3_browser as browser_tools
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent.parent
errors = []
results = []
with sync_playwright() as pw:
    browser = browser_tools.browser_launch(pw)
    context = browser.new_context(offline=True)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda req: errors.append(req.url) if req.url.startswith("http") else None)
    for width, height in ((390,844),(1440,900),(320,844)):
        page.set_viewport_size({"width":width,"height":height})
        page.goto((root/"index.html").as_uri())
        page.wait_for_selector("#pair img")
        assert page.locator("#sample").input_value()=="holdout-week"
        page.get_by_role("link",name="月报",exact=True).click()
        page.wait_for_function('sample.value==="holdout-month"')
        page.locator("#view").select_option("history-1440")
        page.locator("#next").click()
        page.wait_for_function('sample.value==="holdout-training"')
        page.locator("#view").select_option("record")
        page.locator("#group").select_option("周报")
        page.wait_for_function('sample.value==="load"')
        page.locator("#view").select_option("body")
        page.wait_for_function("document.querySelector('#pair article:last-child img').naturalWidth>0")
        page.locator("#search").fill("after/web/load body.png")
        assert page.locator("#results a").count()==1
        page.locator("#sample").select_option("ordinary")
        page.wait_for_function('sample.value==="ordinary" && document.querySelector("#title").innerText.includes("ordinary")')
        page.wait_for_function("Array.from(document.images).length===2 && Array.from(document.images).every(i=>i.naturalWidth>0)")
        page.evaluate("window.scrollTo(0,0)")
        page.screenshot(path=root/f"checks/gallery-{width}.png")
        results.append(page.evaluate("""() => {
            let pairs=0, modes=0, maxOverflow=0;
            for (const key of ids){
                openCase(key); pairs++;
                for(const o of Array.from(view.options)){
                    view.value=o.value; paint(); modes++;
                    maxOverflow=Math.max(maxOverflow, document.documentElement.scrollWidth-innerWidth);
                }
            }
            return {pairs,modes,maxOverflow,width:innerWidth};
        }"""))
        assert results[-1]["maxOverflow"] <= 1 and results[-1]["pairs"]==77
    browser.close()
assert not errors,errors
print(json.dumps(results,indent=2))
