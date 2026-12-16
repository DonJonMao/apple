"""Run after replay and six. Inputs are the synthetic quick and controls directories."""

import json
import os
import sqlite3
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from collect import image
from probe import ROOT, check_source, clock_app, isolated_app, open_summary, sync_playwright, web

from artifacts.decision_425.periods import build as f


def verify(browser, work, case, width, out):
    cutoff = "2026-12-06T14:00:00+08:00"
    with TemporaryDirectory() as folder:
        root = Path(folder)
        local = root / ".local/healthzip.sqlite3"
        web.copy_database(work / ".local/healthzip.sqlite3", local)
        (root / "instant.txt").write_text(cutoff)
        with chdir(root), closing(f.Repository(local)) as repo:
            doc, summary = f.issue(repo, cutoff)
            rid = doc["report_id"]
            (scope,) = summary["graph"]["scopes"]
            focus = scope["followup_focus"]
            origin = focus["origin"]
            historical = f.load_report(repo, origin["source_id"])
            signed = f.read_multi_period(repo, historical, fields=("observation_summary",))
            old = signed["observation_summary"]["graph"]["marks"]
            assert focus["origin_refs"] == [
                origin["preceding_record"]["id"],
                origin["baseline"]["id"],
            ]
            for ref in focus["origin_refs"]:
                mark = summary["graph"]["marks"][ref]
                assert all(
                    mark[k] == old[ref][k]
                    for k in (
                        "revision",
                        "exercise_id",
                        "session_id",
                        "session_exercise_id",
                        "set_position",
                        "load",
                        "value",
                        "condition_id",
                        "occurred_at",
                        "set_started_at",
                    )
                )
        ledger = web.ledger(local)
        with (
            isolated_app(ROOT, root, script=clock_app(ROOT, root)) as base,
            closing(sqlite3.connect(local.as_uri() + "?mode=ro", uri=True)) as connection,
        ):
            connection.row_factory = sqlite3.Row
            context, page, errors = web.connect_page(browser, base, width=width)
            page.set_viewport_size({"width": width, "height": 900 if width == 1440 else 844})
            page.emulate_media(color_scheme="light" if width == 390 else "dark")
            open_summary(page, base + "/?workspace=review&report=" + rid, rid)
            if width == 320:
                page.add_style_tag(content="html{font-size:150%!important}")
            article = page.locator(f'article[data-hz-report-id="{rid}"]')
            events = []
            for selector, expected in (
                (".hz-step", scope["action_refs"]),
                (".hz-origin", focus["origin_refs"]),
            ):
                if selector == ".hz-origin":
                    article.locator(".hz-follow summary").click()
                trigger = article.locator("button" + selector)
                trigger.scroll_into_view_if_needed()
                box = trigger.bounding_box()
                assert min(box["width"], box["height"]) >= 44
                trigger.focus()
                page.keyboard.press("Enter")
                dlg = article.locator("dialog[open]")
                dlg.wait_for()
                assert dlg.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
                if selector == ".hz-origin" and case == "eight":
                    page.screenshot(path=root / "origin.png")
                    image(root / "origin.png", out / "origin.png")
                visible = dlg.inner_text()
                rows = [
                    check_source(connection, item)["row"]
                    for item in dlg.locator("section[data-ref]:visible").all()
                ]
                assert [r["set_uuid"] for r in rows] == expected
                assert all(
                    r["set_number"] == 4
                    and r["revision"] == summary["graph"]["marks"][r["set_uuid"]]["revision"]
                    for r in rows
                )
                if selector == ".hz-origin":
                    assert [r["reps"] for r in rows] == [7, 6]
                    assert [r["ended_at"][:10] for r in rows] == ["2026-11-20", "2026-11-26"]
                else:
                    assert [r["reps"] for r in rows] == {
                        "eight": [6, 8],
                        "five": [6, 5],
                        "six": [6, 6],
                        "early": [6],
                    }[case]
                page.keyboard.press("Escape")
                dlg.wait_for(state="hidden")
                assert trigger.evaluate("n=>n===document.activeElement")
                events.append(
                    dict(
                        button=selector,
                        label=trigger.get_attribute("aria-label"),
                        text=visible,
                        box=box,
                        rows=rows,
                    )
                )
            assert not errors and web.ledger(local) == ledger
            assert (
                page.locator("[data-hz-review-model-calls]").get_attribute(
                    "data-hz-review-model-calls"
                )
                == "0"
            )
            result = dict(
                report=rid,
                signed_origin=origin["source_id"],
                original_revision_match=True,
                events=events,
                read_only=True,
                model_calls=0,
                focus_returned=True,
                width=width,
                browser=browser.version,
            )
            context.close()
            print(case, width, flush=True)
            return result


if __name__ == "__main__":
    quick, controls, out = [Path(value).resolve() for value in sys.argv[1:4]]
    out.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ["CHROME"])
        results = {
            case: verify(browser, (controls if case == "six" else quick) / case, case, width, out)
            for case, width in (("eight", 390), ("five", 320), ("six", 1440), ("early", 390))
        }
        (out / "origin.json").write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n")
        browser.close()
