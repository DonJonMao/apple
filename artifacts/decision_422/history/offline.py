"""Check the evidence links, case selectors and viewport switches without serving the index."""

import itertools
import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent


def check():
    links = set()
    cases = 0
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 320, "height": 844})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((ROOT / "index.html").as_uri())
        for size in (320, 1440):
            page.set_viewport_size({"width": size, "height": 844})
            for case, period, width in itertools.product(range(3), range(2), range(4)):
                for selector, index in (("#branch", case), ("#period", period), ("#width", width)):
                    page.locator(selector).select_option(index=index)
                page.wait_for_function(
                    "Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)"
                )
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                links.update(page.locator("a").evaluate_all("a=>a.map(e=>e.getAttribute('href'))"))
                cases += 1
        for item in links:
            if item.startswith("#"):
                assert page.locator(item).count() == 1
            else:
                assert (ROOT / item).is_file(), item
        assert not errors
        browser.close()
    print(json.dumps(dict(views=cases, links=len(links), errors=errors), indent=2))


if __name__ == "__main__":
    check()
