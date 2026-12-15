"""Exercise the comparison on disk with networking off and no product database."""

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent


def check():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
        out = {"chromium": browser.version, "views": []}
        for width, height, scheme in [(390, 844, "light"), (1440, 900, "dark"), (320, 844, "dark")]:
            ctx = browser.new_context(
                offline=True, viewport=dict(width=width, height=height), color_scheme=scheme
            )
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto((ROOT / "index.html").as_uri())
            tabs = page.locator("nav button")
            assert tabs.count() == 9
            anchors = page.locator("a").evaluate_all("items=>items.map(a=>a.getAttribute('href'))")
            for url in anchors:
                if url.startswith("#"):
                    continue
                assert (ROOT / url).is_file(), url
            for i in range(9):
                tab = tabs.nth(i)
                tab.focus()
                tab.press("Enter")
                assert tab.get_attribute("aria-pressed") == "true"
                assert page.locator("section:visible").count() == 1
                photos = page.locator("section:visible img")
                assert photos.count() == 3
                photos.evaluate_all(
                    "imgs=>Promise.all(imgs.map(i=>{i.loading='eager';return i.decode()}))"
                )
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.locator('a[href="#originals"]').click()
            page.locator(".entry").first.wait_for()
            assert page.locator(".entry").count() == 47
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            link = page.locator('.entry a[href="periods/final/dense/month.md"]')
            with ctx.expect_page() as opened:
                link.click()
            doc = opened.value
            doc.wait_for_load_state()
            # Verify the local file that the reader would open.
            assert doc.url.endswith("/periods/final/dense/month.md")
            assert "杠铃平板卧推" in doc.locator("body").inner_text()
            assert not errors
            out["views"].append(
                dict(
                    width=width,
                    height=height,
                    color=scheme,
                    links=len(anchors),
                    pages=9,
                    images=27,
                    entries=47,
                    offline=True,
                    original_opened=True,
                )
            )
            ctx.close()
        browser.close()
        return out


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False, indent=2))
