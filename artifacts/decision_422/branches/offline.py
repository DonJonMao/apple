"""Verify the branch page, including every local image and evidence link."""

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
    page = browser.new_page(viewport={"width": 320, "height": 844})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((root / "index.html").as_uri())
    links = set(page.locator("a").evaluate_all("a=>a.map(e=>e.getAttribute('href'))"))
    for url in links:
        if url.startswith("#"):
            assert page.locator(url).count() == 1
        else:
            assert (root / url).exists()
    assert page.locator("article").count() == 18
    page.locator("details").evaluate_all("items=>items.forEach(d=>d.open=true)")
    page.locator("img").evaluate_all("els=>els.forEach(e=>e.loading='eager')")
    page.wait_for_function("Array.from(document.images).every(e=>e.complete&&e.naturalWidth)")
    for width in (320, 390, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert not errors
    print(
        json.dumps(
            dict(views=3, links=len(links), images=page.locator("img").count(), errors=errors),
            indent=2,
        )
    )
    browser.close()
