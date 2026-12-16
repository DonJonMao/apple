"""Verify a local copy of the review bundle. Leave historical originals untouched."""

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from make_index import ROOT, build


def read(path):
    return json.loads((ROOT / path).read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_files():
    saved = ROOT / "SHA256SUMS"
    if saved.exists():
        for line in saved.read_text().splitlines():
            digest, name = line.split("  ", 1)
            path = (ROOT / name).resolve()
            assert path.is_relative_to(ROOT) and sha(path) == digest, name
    assert (ROOT / "index.html").read_text() == build()
    for name in ["training/verify", "offline/verify", "periods/compare", "apple/compare"]:
        subprocess.run([sys.executable, "-B", ROOT / f"{name}.py"], cwd=ROOT, check=True)
    originals = read("replay/sources.json")
    assert len(originals) == 218
    for name, digest in originals.items():
        assert sha(ROOT / "replay" / name) == digest, name
    history = read("periods/history.json")
    for stage in ["before", "after"]:
        assert len(history[stage]) == 36
        for row in history[stage]:
            name = ROOT / "periods" / stage / row["case"] / row["kind"]
            meta = read(name.with_suffix(".json"))
            assert meta["report"] == row["report"]
            assert sha(name.with_suffix(".md")) == row["sha256"] == meta["sha256"]
    for fixture in ["personal", "targets"]:
        timing = read(f"timing/{fixture}.json")
        durations = timing["reopen_s"]
        assert (
            len(durations) == 31 and len(timing["warm_s"]) == 30 and timing["identical_downloads"]
        )
        assert durations[0] <= 3 and sorted(durations[1:])[28] == timing["hot_reopen_p95"] <= 1
    summary = read("verification.json")
    for key in ["verification_ok", "code_unchanged", "all_passed"]:
        assert summary[key]
    snapshot = read("source.json")
    entries = snapshot["files"]
    encoded = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(encoded).hexdigest() == snapshot["sha256"] == summary["source_before_sha256"]
    )
    assert snapshot["sha256"] == summary["source_after_sha256"] and len(entries) == 983
    assert sum(w["outcome_counts"]["passed"] for w in summary["workers"]) == 4737
    assert summary["coverage"]["exact_identity_match"] and summary["outcome_counts"] == {
        "passed": 4737
    }
    print("Verified source manifest, 218 replay originals, 72 history reads and service timing.")


def check_source(project):
    for path, digest in read("source.json")["files"].items():
        assert sha(project / path) == digest, path
    for issue in csv.DictReader((ROOT / "issues.csv").read_text().splitlines()):
        file, line = issue["代码位置"].split("#L")
        assert 0 < int(line) <= len((project / "src/healthzip" / file).read_text().splitlines())
    print("Verified all listed files in product checkout.")


def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        chrome = p.chromium.launch(executable_path=os.environ["CHROME"])
        for width, height, theme, scale in (
            (390, 844, "light", 100),
            (1440, 900, "dark", 100),
            (320, 844, "dark", 150),
        ):
            page = chrome.new_page(
                viewport={"width": width, "height": height}, color_scheme=theme, offline=True
            )
            errors, network = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "request",
                lambda r: network.append(r.url) if not r.url.startswith("file:") else None,
            )
            page.goto((ROOT / "index.html").as_uri())
            page.add_style_tag(content=f"html{{font-size:{scale}%}}")
            assert page.evaluate("!navigator.onLine")
            for link in page.locator("a[href],img[src]").evaluate_all(
                "els=>els.map(e=>e.getAttribute('href')||e.getAttribute('src'))"
            ):
                if link.startswith("#"):
                    assert page.locator(link).count() == 1
                else:
                    path = (ROOT / link).resolve()
                    assert path.is_relative_to(ROOT) and path.is_file(), link
            assert page.locator("img").count() == 22
            assert page.evaluate("[...document.images].every(i=>i.complete && i.naturalWidth>0)")
            for item in page.locator("nav a").all():
                item.focus()
                item.press("Enter")
                target = item.get_attribute("href")
                page.locator(target).wait_for(state="visible")
                assert page.locator("section:visible").count() == 1
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
                    width,
                    target,
                )
            assert page.locator("li:visible a").count() == 291
            page.locator("#q").fill("incline_prior")
            assert page.locator("li:visible a").count() == 9
            page.locator("#q").fill("周报")
            assert page.locator("li:visible a").count() == 122
            assert not errors and not network, (errors, network)
            print(width, theme, scale, "offline navigation, links, 22 images and 291 documents OK")
            page.close()
        chrome.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable evidence checks")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--source", type=Path, help="path to the tested product checkout")
    args = parser.parse_args()
    check_files()
    if args.source:
        check_source(args.source)
    if args.browser:
        browser()
