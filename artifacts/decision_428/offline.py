"""Exercise the deliverable over file:// without an app, network, or database."""

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ["CHROME"])
    results = []
    for width, height, color, font in (
        (390, 844, "light", 16), (320, 620, "dark", 24), (1440, 900, "dark", 16)
    ):
        page = browser.new_page(viewport=dict(width=width, height=height), color_scheme=color)
        errors, remote = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: None if req.url.startswith("file:") else remote.append(req.url))
        page.goto((ROOT / "index.html").as_uri())
        page.add_style_tag(content=f"html {{font-size:{font}px}}")
        ids = page.locator("option").evaluate_all("(e)=>e.map(o=>o.value)")
        seen = []
        pictures = 0
        for key in ids:
            card = page.locator("section:visible")
            assert card.get_attribute("id") == key and card.locator("article").count() == 2
            assert len(card.inner_text()) > 150
            seen.append(key)
            for summary in card.locator("summary").all():
                summary.focus()
                page.keyboard.press("Enter")
                img = card.locator("details[open] img")
                assert img.is_visible() and img.evaluate("el=>el.complete && el.naturalWidth>0")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                page.keyboard.press("Enter")
                pictures += 1
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.locator("#next").click()
        assert page.locator("select").input_value() == ids[0]
        page.locator("#prev").click()
        assert page.locator("select").input_value() == ids[-1]
        page.select_option("select", "corrected")
        assert page.locator("#corrected").is_visible()
        links = page.locator("a").evaluate_all("(e)=>e.map(a=>a.getAttribute('href'))")
        for link in links:
            target = (ROOT / link).resolve()
            assert target.is_relative_to(ROOT) and target.is_file(), link
        assert not errors and not remote
        results.append(dict(browser=browser.version, width=width, height=height, theme=color,
                            root_px=font, seen=seen, links=len(links), pictures=pictures,
                            page_errors=errors, remote=remote, overflow=False))
        page.close()
    browser.close()
    (ROOT / "offline.json").write_text(json.dumps(results, indent=1) + "\n")
