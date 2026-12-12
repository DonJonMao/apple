"""Check every local link and generated gallery option with a real offline browser."""
import json
from pathlib import Path

from monthly_report_v3_browser import browser_launch
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
tested = set()
with sync_playwright() as pw:
    browser = browser_launch(pw)
    page = browser.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto((root / 'index.html').as_uri())
    for width in [320, 390, 1440]:
        page.set_viewport_size({"width": width, "height": 844 if width < 1440 else 900})
        assert page.evaluate("document.documentElement.scrollWidth") <= width
    for kind in ["周报", "月报", "训前"]:
        page.select_option("#kind", label=kind)
        items = page.locator("#which option").evaluate_all("a=>a.map(e=>e.value)")
        for key in items:
            page.select_option("#which", key)
            for choice in page.locator("#where option").evaluate_all("a=>a.map(e=>e.value)"):
                page.select_option("#where", choice)
                for width in ["390", "1440"]:
                    page.select_option("#width", width)
                    links = page.locator("a").evaluate_all("a=>a.map(e=>e.getAttribute('href'))")
                    for link in links:
                        assert link and (root / link).is_file(), link
                        tested.add(link)
                    assert page.evaluate("async()=>{for(const i of document.images)await i.decode();return document.images.length}") == 2
    assert len(tested) > 200
    page.goto((root / "blind/index.html").as_uri())
    for i in range(14):
        page.click('#next')
        page.evaluate("document.getElementById('card').decode()")
        assert str(i+1) in page.inner_text('#counter')
    assert not errors, errors
    print(json.dumps(dict(links=len(tested), blind_slides=14, errors=errors, chromium=browser.version)))
    browser.close()
