"""Browse the delivered pages from file:// with all outbound requests disabled."""

import itertools
import json
import os
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
out = Path(sys.argv[1])
result = dict(pages={}, errors=[], external=[], missing=[], actions=0)
links = set()


def check(p):
    for ref in p.locator("img[src],a[href]").evaluate_all("es=>es.map(e=>e.src||e.href)"):
        url = urlsplit(ref)
        if url.scheme == "file":
            target = Path(unquote(url.path))
            links.add(str(target.relative_to(root)))
            if not target.is_file():
                result["missing"].append(str(target.relative_to(root)))
    return p.evaluate(
        """()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,failed:[...document.images].filter(e=>e.complete && !e.naturalWidth).map(e=>e.src)})"""
    )


with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=os.getenv("CHROME"), args=["--no-sandbox"])
    c = b.new_context(viewport=dict(width=390, height=844))
    c.route("http**/*", lambda r: r.abort())
    p = c.new_page()
    p.on(
        "request", lambda r: result["external"].append(r.url) if r.url.startswith("http") else None
    )
    p.on("pageerror", lambda e: result["errors"].append(str(e)))
    for f in [
        root / "index.html",
        *sorted(root.glob("*/index.html")),
        *sorted(root.glob("visual/*/*/replay.html")),
    ]:
        key = str(f.relative_to(root))
        p.goto(f.as_uri())
        p.set_default_timeout(4000)
        result["pages"][key] = {}
        for w in [320, 390, 1440]:
            p.set_viewport_size(dict(width=w, height=900 if w > 390 else 844))
            p.wait_for_timeout(90)
            result["pages"][key][w] = check(p)
        if key == "index.html":
            for view, width, tone in itertools.product(
                ("week", "month", "review"), ("390", "1440"), ("light", "dark")
            ):
                for k, v in [("view", view), ("width", width), ("tone", tone)]:
                    p.locator("#" + k + ' button[value="' + v + '"]').click()
                result["actions"] += 3
                p.wait_for_function("()=>[...document.images].every(e=>e.complete)")
                check(p)
            for group in ["pick", "walk"]:
                for button in p.locator("#" + group + " button").all():
                    button.click()
                    p.wait_for_function("()=>[...document.images].every(e=>e.complete)")
                    result["actions"] += 1
                    check(p)
        if f.name == "replay.html":
            p.get_by_text("切换明暗", exact=True).click()
            if "month" in key:
                p.locator('[data-date="2026-11-10"]').click()
                p.locator(".hz-selection button").click()
                expected = 3
            else:
                p.locator(".hz-toggle button").last.click()
                p.locator(".hz-week-row").nth(1).click()
                expected = 2 if "wed" in key else 3
            assert p.locator("dialog[open] .hz-proof-row").count() == expected
            p.keyboard.press("Escape")
            result["actions"] += 4
            assert not p.locator("dialog[open]").count()
    b.close()
result["links"] = len(links)
result["missing"] = sorted(set(result["missing"]))
bad = [
    (page, v)
    for page, row in result["pages"].items()
    for v in row.values()
    if v["scroll"] > v["width"] + 1 or v["failed"]
]
result["layout_or_image_errors"] = bad
out.write_text(json.dumps(result, indent=2, ensure_ascii=False))
print(
    result["actions"],
    len(result["pages"]),
    len(links),
    bad[:3],
    result["errors"][:2],
    result["missing"][:8],
)
assert not bad and not any(result[k] for k in ("missing", "external", "errors"))
