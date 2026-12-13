"""Check local links and open the standalone delivery without a web server."""

import json
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
count = 0
missing = []
pages = {path: BeautifulSoup(path.read_text(), "html.parser") for path in root.rglob("*.html")}


def verify(f, href):
    global count
    url = urlsplit(href)
    assert not url.scheme and not url.netloc, (f, href)
    target = (f.parent / unquote(url.path)).resolve() if url.path else f
    count += 1
    if not target.is_relative_to(root) or not target.is_file():
        missing.append((str(f.relative_to(root)), href))
    elif url.fragment and target in pages and not pages[target].find(id=unquote(url.fragment)):
        missing.append((str(f.relative_to(root)), href))


for path, soup in pages.items():
    for item in soup.find_all(["a", "img"]):
        verify(path, item["href"] if item.name == "a" else item["src"])
for path in [*root.glob("*.md"), *root.glob("*/README.md")]:
    for val in re.findall(r"\]\(([^)]+)\)", path.read_text()):
        verify(path, val)
print("local", count, "unresolved", len(missing), missing[:16], flush=True)
assert not missing
receipt = {"local_references": count, "html_pages": len(pages), "viewports": []}
errors = []
with sync_playwright() as pw:
    b = pw.chromium.launch(
        headless=True, executable_path=os.environ["CHROME"], args=["--no-sandbox"]
    )
    page = b.new_page()
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.route("http**/*", lambda r: r.abort())
    for w in [1440, 390, 320]:
        page.set_viewport_size({"width": w, "height": 900 if w == 1440 else 844})
        for f in pages:
            page.goto(f.as_uri())
            assert page.evaluate("document.documentElement.scrollWidth") <= w + 1, (f, w)
        page.goto((root / "index.html").as_uri())
        page.screenshot(path=root / "checks" / f"index-{w}.png")
        items = page.locator("details")
        assert items.count() == 39
        page.evaluate("""() => {
            for(const d of document.querySelectorAll('details')) d.open=true;
            for(const i of document.images) i.loading='eager';
        }""")
        page.wait_for_function(
            "Array.from(document.images).every(i=>i.complete && i.naturalWidth===390)"
        )
        assert page.evaluate("document.documentElement.scrollWidth") <= w + 1
        assert page.locator("img").count() == 78
        page.goto((root / "index.html").as_uri() + "#third-week")
        page.wait_for_selector("#third-week[open]")
        receipt["viewports"].append(
            {"width": w, "cases": 39, "loaded_images": 78, "no_overflow": True}
        )
    receipt["browser"] = b.version
    assert not errors, errors
    b.close()
(root / "checks/offline.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
print(receipt)
