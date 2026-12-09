"""Verify target correction and frozen judgment links in Chromium."""

from __future__ import annotations

import argparse
import json
import os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from muscle_judgment_browser import (
    FIXTURE_MODEL,
    WIDTHS,
    _clock_script,
    _consent,
    _endpoint,
    _nav,
    _report_case,
    _source_dirty,
    _source_revision,
)
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.target_attribution import target_attribution_options
from tests.muscle_judgment_fixture import BENCH, CHEST, seed_judgment_user
from tests.muscle_judgment_public_fixture import seed_public_judgment_knowledge

ROOT = Path(__file__).resolve().parents[2]
SHOULDER = "muscle.deltoid"


def verify(browser, source, folder, width):
    database = folder / ".local" / "healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        original = seed_judgment_user(repo)["records"]["2026-11-23"][BENCH]
        service = TrainingService(repo)
        identity = original["set_uuid"]
        original = service.get_set(identity)
    clock, script = _clock_script(source, folder)
    with isolated_app(source, folder, script=script) as base, browser.new_context(
            viewport={"width": width, "height": 844}) as context:
        outside = []

        def local_only(route):
            if route.request.url.startswith(base + "/"):
                route.continue_()
            else:
                outside.append(route.request.url)
                route.abort()

        context.route("http**/*", local_only)
        page = context.new_page()
        page.goto(base)
        _nav(page, width, "训练")
        check = BrowserCheck(page, database, folder)
        check.wait(lambda: check.testid("strength-home").is_visible())
        check.frame.locator('[data-action="select-date"][data-date="2026-11-23"]').click()
        check.click("open-session", original["session_id"])
        check.click("set-menu", identity)
        check.action("set-details", identity).click()
        page.get_by_text("部位研判归属更正", exact=True).click()
        select = page.get_by_test_id("stSelectbox").filter(has=page.get_by_text("更正为", exact=True))
        choose = select.get_by_role("combobox", name="更正为")
        select.scroll_into_view_if_needed()
        select.get_by_role("button", name="Open", exact=True).click()
        choose.fill("三角肌")
        popup = page.get_by_role("listbox", name="更正为")
        expect(popup).to_be_visible()
        popup.get_by_role("option", name="三角肌", exact=True).click()
        page.get_by_role("button", name="保存部位归属更正", exact=True).click()
        expect(page.get_by_text("已保存部位归属更正", exact=True)).to_be_visible()
        with closing(Repository(database)) as repo:
            service = TrainingService(repo)
            assert service.get_set(identity) == original
            saved = target_attribution_options(service, original, cutoff_time=clock.read_text())
            assert saved["target_ids"] == [SHOULDER] and saved["revision"] == 1
        assert not outside, outside
    return {"width": width, "from_target_id": CHEST, "to_target_id": SHOULDER, "set_uuid": identity,
            "set_revision": original["revision"], "correction_event_id": saved["last_correction"],
            "corrected_at": saved["recorded_at"], "outside_requests": len(outside), "original_fields_unchanged": True}


def verify_short_report(browser, source, folder, width, public_sources):
    database = folder / ".local" / "healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        fixture = seed_judgment_user(repo)
    original = fixture["records"]["2026-10-19"][BENCH]
    _, script = _clock_script(source, folder)
    with _endpoint() as (endpoint, requests, _):
        seed_public_judgment_knowledge(database.parent / "knowledge", endpoint=endpoint + "/v1/chat/completions",
                                      sources=public_sources)
        environment = {"HEALTHZIP_AI_API_KEY": "controlled-synthetic", "HEALTHZIP_AI_BASE_URL": endpoint,
                       "HEALTHZIP_AI_MODEL": FIXTURE_MODEL, "HEALTHZIP_AI_TIMEOUT_SECONDS": "5"}
        with patch.dict(os.environ, environment), isolated_app(source, folder, script=script) as base, \
                browser.new_context(viewport={"width": width, "height": 844}, accept_downloads=True) as context:
            context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page = context.new_page()
            _consent(page, base)
            _nav(page, width, "复盘")
            page.get_by_role("button", name="比较范围", exact=True).click()
            display_count = page.get_by_role("spinbutton", name="显示日历周数")
            display_count.fill("2")
            display_count.press("Enter")
            expect(display_count).to_have_value("2")
            display_count.press("Escape")
            report, receipt = _report_case(page, width, base, database, "week", original["set_uuid"], source_count=2)
        assert report["multi_period"]["window"]["display_count"] == 2
        assert receipt["reading"]["record_revision"] == str(original["revision"]) and len(requests) == 1
    return {"width": width, "display_count": 2, "record_date": "2026-10-19", "model_calls": len(requests), **receipt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--short-report", action="store_true")
    parser.add_argument("--public-sources", type=Path)
    args = parser.parse_args()
    source = args.app_root.resolve()
    environment = {"HEALTHZIP_AI_API_KEY": "", "HEALTHZIP_AI_BASE_URL": "",
                   "NO_PROXY": "127.0.0.1,localhost,::1", "no_proxy": "127.0.0.1,localhost,::1"}
    with patch.dict(os.environ, environment), sync_playwright() as playwright, \
            TemporaryDirectory(prefix="muscle-target-attribution-browser-") as temp:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        views = []
        for width in WIDTHS:
            folder = Path(temp) / str(width)
            folder.mkdir()
            if args.short_report:
                views.append(verify_short_report(browser, source, folder, width, args.public_sources))
            else:
                views.append(verify(browser, source, folder, width))
        result = {"chromium": browser.version, "source_commit": _source_revision(source), "source_dirty": _source_dirty(source),
                  "synthetic_only": True, "viewports": views}
        browser.close()
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
