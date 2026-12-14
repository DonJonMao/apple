"""Offline Chromium smoke test, including every case and relative link."""

import json
import os
from html.parser import HTMLParser
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
links = set()


class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for name, path in attrs:
            if name in ["href", "src"] and path not in ["../index.html", "#bodies"]:
                assert (root / path).is_file() and (root / path).resolve().is_relative_to(root)
                links.add(path)


Links().feed((root / "index.html").read_text())
errors = []
log = {"links": len(links), "checked": {}, "errors": errors}
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
    ctx = browser.new_context(offline=True)
    page = ctx.new_page()
    page.on("pageerror", lambda m: errors.append(str(m)))
    page.on("request", lambda r: errors.append(r.url) if not r.url.startswith("file:") else None)
    page.goto((root / "index.html").as_uri())
    for width in [320, 390, 1440]:
        page.set_viewport_size(dict(width=width, height=900 if width == 1440 else 844))
        rows = page.locator("details")
        assert rows.count() == 22
        for d in rows.all():
            d.locator("summary").click()
            for img in d.locator("img").all():
                img.scroll_into_view_if_needed()
                img.evaluate("img=>img.decode()")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            d.locator("summary").click()
        log["checked"][width] = rows.count()
    browser.close()
(root / "offline.json").write_text(json.dumps(log, ensure_ascii=False, indent=1))
assert not errors
