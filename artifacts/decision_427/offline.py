"""Check a local, already extracted delivery with the network disconnected."""

import json
import os
import sys
from hashlib import sha256
from pathlib import Path

from playwright.sync_api import sync_playwright


def check_downloads(base):
    """Match the included report bytes to the issue and browser records in each workspace."""
    receipts = json.loads((base / "web/receipts.json").read_text())
    branches = json.loads((base / "follow/downloads.json").read_text())
    checked = 0
    for version, stage in [("old", "before"), ("new", "after")]:
        reports, web = base / "reports" / version, base / "web" / version
        records = receipts[version]["records"]
        for name, info in json.loads((reports / "index.json").read_text()).items():
            case, period = name.rsplit("-", 1)
            visit = records.get(f"{case}:390:{period}")
            if not visit:
                visit = json.loads((web / case / f"{period}-390/result.json").read_text())
            content = (reports / f"{name}.md").read_bytes()
            assert len(content) == info["bytes"] and visit["id"] == info["id"], name
            digest = sha256(content).hexdigest()
            assert digest == info["sha256"] == visit["download"]["sha256"], name
            assert digest == visit["reopen"]["sha256"], name
            checked += 1
        for case, triplet in branches[stage].items():
            visit = records[f"{case}:390:week:menu"]
            content = (web / case / "week-390-menu/download.md").read_bytes()
            assert sha256(content).hexdigest() == triplet["next"] == visit["download"]["sha256"]
            for period in ("week", "month"):
                assert visit[f"prior_{period}"]["sha256"] == triplet[period]
            checked += 1
        for name, visit in records.items():
            assert visit["read_only"] and not visit["errors"], name
            for stage_key in (["reopen", "refresh"] if visit["entry"] == "menu" else ["reopen"]):
                assert visit[stage_key]["sha256"] == visit["download"]["sha256"], name
    return checked


def verify(base):
    if (base / "SHA256SUMS").exists():
        for line in (base / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ", 1)
            assert sha256((base / name).read_bytes()).hexdigest() == digest, name
    home = base / "index.html"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["CHROME"], args=["--no-sandbox"])
        results = {"signed_reports": check_downloads(base)}
        for width, dark in [(390, False), (320, True), (1440, True)]:
            page = browser.new_page(
                viewport={"width": width, "height": 844},
                color_scheme="dark" if dark else "light",
                reduced_motion="reduce",
                offline=True,
            )
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "request",
                lambda req: errors.append(req.url) if req.url.startswith("http") else None,
            )
            page.goto(home.as_uri())
            if width == 320:
                page.add_style_tag(content="html{font-size:150%!important}")
            assert page.locator("#baseline-week").is_visible()
            links = page.locator("a").evaluate_all("a=>a.map(el=>el.getAttribute('href'))")
            assert all((base / n).is_file() for n in links), [
                n for n in links if not (base / n).is_file()
            ]
            buttons = page.locator("button[data-show]").all()
            assert len(buttons) >= 20
            for b in buttons:
                b.click()
                sec = page.locator("section:visible")
                assert sec.count() == 1 and b.get_attribute("data-show") == sec.get_attribute("id")
                assert sec.locator("article").count() == 2
                assert sec.locator("img").evaluate_all(
                    "xs=>xs.length===2&&xs.every(i=>i.naturalWidth>0)"
                )
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            assert not errors, errors
            results[str(width)] = dict(
                chromium=browser.version,
                views=len(buttons),
                references=len(links),
                errors=errors,
                offline=True,
            )
            page.close()
        browser.close()
        return results


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1]).resolve()), indent=1))
