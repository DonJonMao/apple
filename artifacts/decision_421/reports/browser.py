"""Exercise signed weekly/monthly evidence, local-only with a fresh synthetic DB."""

import gzip
import json
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

import monthly_report_v3_browser as web
from decision_replay_419 import open_summary, screen
from playwright.sync_api import sync_playwright

from healthzip import __file__ as installed
from healthzip.db.repository import Repository
from tests.muscle_judgment_fixture import PULLDOWN, ROW
from tests.report_fixture_421 import BENCH, CASES, INCLINE, replay

web.ROOT = Path(installed).resolve().parents[2]


def capture(browser, folder, case):
    path = folder / case
    path.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp, chdir(tmp):
        work = Path(tmp)
        db = work / ".local/healthzip.sqlite3"
        with closing(Repository(db)) as repo:
            data, docs = replay(repo, case)
            cutoff = max(docs)
            doc, s = docs[cutoff]
            (path / "input.json.gz").write_bytes(
                gzip.compress(json.dumps(data, ensure_ascii=False, default=str).encode(), mtime=0)
            )
            (path / "summary.json.gz").write_bytes(
                gzip.compress(json.dumps(s, ensure_ascii=False).encode(), mtime=0)
            )
        rid = doc["report_id"]
        ledger = web.ledger(db)
        with web.isolated_app(
            web.ROOT, work, script=web.wrapper(work, cutoff=cutoff, period=s["period"])
        ) as base:
            context, page, errors = web.connect_page(browser, base, width=390)
            url = base + "/?workspace=review&report=" + rid
            try:
                open_summary(page, url, rid)
                result = {
                    "id": rid,
                    "cutoff": cutoff,
                    "period": s["period"],
                    "model_calls": int(
                        page.locator("[data-hz-review-model-calls]").get_attribute(
                            "data-hz-review-model-calls"
                        )
                    ),
                }
                assert result["model_calls"] == 0
                for width, fontsize in [(390, 100), (1440, 100), (320, 100), (320, 150)]:
                    if width != 390 and case not in ("partial", "midweek"):
                        continue
                    page.set_viewport_size(
                        {"width": width, "height": 900 if width == 1440 else 844}
                    )
                    if fontsize == 150:
                        page.add_style_tag(content="html {font-size:150% !important}")
                    page.wait_for_timeout(160)
                    name = f"first-{width}-{fontsize}"
                    measured = screen(page, path, name)
                    assert measured["overflow"] <= 1, measured
                    for key, line in s["brief"].items():
                        assert not line or measured["boxes"][key]["text"] == line
                    result[name] = measured
                result["download"] = web.download_report(
                    page, doc["markdown"], path / "download.md"
                )
                if s["version"] == "observation-reading-7":
                    page.set_viewport_size({"width": 390, "height": 844})
                    open_summary(page, url, rid)
                    items = page.locator('[data-hz-brief="finding"] a.hz-observation-claim')
                    if case in ("partial", "late"):
                        item = items.filter(has_text="上斜").first
                        expected = data["result"]["records"]["2026-11-25"][INCLINE]
                    elif case == "before_anchor":
                        item = items.filter(has_text="平板").first
                        expected = data["result"]["records"]["2026-11-25"][BENCH]
                    elif case in ("midweek", "main", "none", "wednesday") or case.startswith(
                        "back"
                    ):
                        item = page.locator('[data-hz-brief="action"] a.hz-observation-link')
                        expected = data["result"]["records"]["2026-11-25"][
                            ROW
                            if case == "back_reversed"
                            else PULLDOWN
                            if case.startswith("back")
                            else BENCH
                        ]
                    else:
                        second = case in ("rise", "rest_changed")
                        item = items.filter(has_text="上斜" if second else "平板").first
                        expected = data["result"]["saved"]["exercises"][int(second)]["sets"][0]
                    text = item.inner_text()
                    item.focus()
                    item.press("Enter")
                    uid = expected["set_uuid"]
                    page.locator(f'[data-hz-selected-set-id="{uid}"]').wait_for(
                        state="attached", timeout=10000
                    )
                    screen(page, path, "original")
                    assert (
                        f"原组修订 {expected['revision']} · {uid}"
                        in page.get_by_test_id("stMain").inner_text()
                    )
                    result["drill"] = dict(
                        link=text,
                        selected=uid,
                        revision=expected["revision"],
                        reps=expected["reps"],
                        load=expected["load_value"],
                        unit=expected["load_unit"],
                    )
                    if case == "midweek":
                        open_summary(page, url, rid)
                        page.locator('[data-hz-brief="body"] a.hz-observation-link').click()
                        pair = data["result"]["records"]
                        first = pair["2026-11-21"][BENCH]["set_uuid"]
                        page.locator(f'[data-hz-selected-set-id="{first}"]').wait_for(
                            state="attached", timeout=8000
                        )
                        screen(page, path, "body")
                        refs = [pair[d][BENCH]["set_uuid"] for d in ("2026-11-05", "2026-11-10")]
                        (pos,) = [
                            j
                            for j, i in enumerate(s["brief_links"]["body"])
                            if s["evidence"][i]["refs"] == refs
                        ]
                        page.get_by_role("combobox", name="选择要核对的结论").click()
                        page.get_by_role("option").nth(pos).click()
                        page.locator(f'[data-hz-selected-set-id="{refs[0]}"]').wait_for(
                            state="attached", timeout=8000
                        )
                        web.settled(page)
                        page.get_by_role("combobox", name="核对原组的日期与时刻").click()
                        page.get_by_role("option").last.click()
                        page.locator(f'[data-hz-selected-set-id="{refs[1]}"]').wait_for(
                            state="attached", timeout=8000
                        )
                        screen(page, path, "counterexample")
                        assert "405 分钟" in page.get_by_test_id("stMain").inner_text()
                        result["body"] = {"first": first, "counterexample": refs}
                assert not errors, errors
                assert web.ledger(db) == ledger
                result["unchanged"] = True
                (path / "receipt.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
                print(case, rid, flush=True)
            except Exception:
                page.screenshot(path=path / "error.png")
                (path / "error.txt").write_text(page.get_by_test_id("stMain").inner_text())
                raise
            finally:
                context.close()


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = web.browser_launch(pw)
        try:
            for case in sys.argv[2:] or CASES:
                capture(browser, Path(sys.argv[1]).resolve(), case)
        finally:
            browser.close()
