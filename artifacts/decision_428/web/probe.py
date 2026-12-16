"""Open selected issued pages and independently check what the evidence dialog prioritises."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from artifacts.decision_427.web.browser import (
    ROOT,
    clock_app,
    isolated_app,
    open_summary,
    sync_playwright,
    web,
)


def check_source(connection, element):
    uid = element.get_attribute("data-ref")
    original = dict(
        connection.execute(
            """SELECT set_uuid, session_exercise_id, session_id, set_number, revision, exercise_id,
            reps, rir, load_value, started_at, ended_at, rest_recorded_s, rest_recorded_method
            FROM strength_set WHERE set_uuid=?""",
            (uid,),
        ).fetchone()
    )
    assert original["revision"] == int(element.get_attribute("data-revision"))
    text = element.inner_text()
    assert f"{original['reps']} 次" in text
    assert "结束 " + original["ended_at"][11:16] in text
    details = element.locator("details")
    details.locator("summary").click()
    audit = details.inner_text()
    for token in (uid, original["session_exercise_id"], f"原组修订 {original['revision']}"):
        assert token in audit
    details.locator("summary").click()
    return {"row": original, "text": text, "audit": audit}


def sleep_sample(connection, entry):
    # These generated inputs use one complete asleep segment per night.
    (key,) = [x for x in entry["audit"].splitlines() if x.startswith("health_sample:")]
    row = dict(
        connection.execute(
            """SELECT s.id, start_utc, end_utc, r.available_at, source_name, source_version, device,
                  source_record_id, metadata_json, r.revision_id
           FROM health_sample s JOIN source_revision r ON r.record_id=s.id
           WHERE r.table_name='health_sample' AND s.id=?""",
            (int(key.split(":")[1]),),
        ).fetchone()
    )
    metadata = json.loads(row.pop("metadata_json"))
    row["protocol"] = metadata["protocol_id"]
    parse = datetime.fromisoformat
    minutes = (parse(row["end_utc"]) - parse(row["start_utc"])).total_seconds() / 60
    assert f"{minutes:g} 分钟" in entry["text"]
    assert row["available_at"] in entry["audit"]
    assert parse(row["available_at"]) < parse(entry["row"]["started_at"])
    assert all(
        row[k] in entry["audit"] for k in ("source_name", "source_version", "device", "protocol")
    )
    row["minutes"] = minutes
    return row


def probe(browser, source, out, case):
    week = case in ("eight", "five", "early")
    if case == "six":
        week = True
        source = source.parent / "controls"
        db = source / case / ".local/healthzip.sqlite3"
        data = json.loads((source / case / "week.json").read_text())
        rid, today = data["report"], data["cutoff"]
    elif week:
        bundle = source / case / "week-390-menu"
        db = bundle / "signed.sqlite3"
        rid = json.loads((bundle / "result.json").read_text())["id"]
        today = "2026-12-06T14:00:00+08:00"
    else:
        db = source / case / ".local/healthzip.sqlite3"
        data = json.loads((source / case / "month.json").read_text())
        rid, today = data["report"], data["cutoff"]
    dest = out / case
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as folder:
        root = Path(folder)
        local = root / ".local/healthzip.sqlite3"
        web.copy_database(db, local)
        (root / "instant.txt").write_text(today)
        ledger = web.ledger(local)
        with (
            isolated_app(ROOT, root, script=clock_app(ROOT, root)) as base,
            closing(sqlite3.connect(local.as_uri() + "?mode=ro", uri=True)) as connection,
        ):
            connection.row_factory = sqlite3.Row
            context, page, errors = web.connect_page(browser, base, width=320)
            page.set_viewport_size({"width": 320, "height": 844})
            page.emulate_media(color_scheme="dark", reduced_motion="reduce")
            open_summary(page, base + "/?workspace=review&report=" + rid, rid)
            page.add_style_tag(content="html{font-size:150%!important}")
            page.wait_for_timeout(180)
            article = page.locator(f'article[data-hz-report-id="{rid}"]')
            first = article.inner_text()
            stats = page.evaluate("""()=>({width:innerWidth,height:innerHeight,
                overflow:document.documentElement.scrollWidth-innerWidth,
                dark:matchMedia('(prefers-color-scheme: dark)').matches,
                font:getComputedStyle(document.documentElement).fontSize})""")
            assert stats == dict(width=320, height=844, overflow=0, dark=True, font="24px"), stats
            page.screenshot(path=dest / "first.png")
            clicks = []
            targets = [".hz-step", ".hz-finding"]
            if week and case != "early":
                targets.append(".hz-rep-line" if case == "six" else ".hz-rep-line.hz-change")
            if case in {"m01", "tired"}:
                targets.append(".hz-pair")
            if case == "complex":
                targets.append(".hz-slot-compare")
            for selector in targets:
                trigger = article.locator("button" + selector).last
                trigger.scroll_into_view_if_needed()
                trigger.focus()
                size = trigger.bounding_box()
                assert size["height"] >= 44 and size["width"] >= 44
                page.keyboard.press("Enter")
                dialog = article.locator("dialog[open]")
                dialog.wait_for()
                assert dialog.evaluate("n=>n.scrollWidth<=n.clientWidth+1")
                page.screenshot(path=dest / (selector[1:] + ".png"))
                visible = dialog.locator("section[data-ref]:visible")
                landing = dict(
                    button=selector,
                    label=trigger.get_attribute("aria-label"),
                    box=size,
                    text=dialog.inner_text(),
                    all=dialog.locator("section[data-ref]").count(),
                    expanded=[check_source(connection, entry) for entry in visible.all()],
                )
                rows = landing["expanded"]
                if case == "m01" and selector == ".hz-pair":
                    for entry in rows:
                        entry["sleep"] = sleep_sample(connection, entry)
                    assert "405 分钟" in landing["text"]
                    assert "11-01" not in landing["text"]
                    assert rows[0]["row"]["ended_at"].startswith("2026-11-21")
                    assert rows[1]["row"]["ended_at"].startswith("2026-11-25")
                    assert [e["row"]["reps"] for e in rows[:5]] == [10, 8, 12, 9, 10]
                    assert [e["sleep"]["minutes"] for e in rows[:5]] == [450, 450, 450, 450, 405]
                if case == "tired" and selector == ".hz-pair":
                    assert "自报疲劳 0" in landing["text"] and "量表未确认" in landing["text"]
                if case == "complex" and selector == ".hz-finding":
                    decline = sorted(
                        (r["row"]["ended_at"], r["row"]["reps"])
                        for r in rows
                        if r["row"]["exercise_id"] == "custom.press" and r["row"]["set_number"] == 1
                    )
                    assert [n for _, n in decline] == [11, 10, 9, 8, 7]
                if case == "complex" and selector == ".hz-slot-compare":
                    assert [r["row"]["reps"] for r in rows] == [8, 6]
                if week and (selector != ".hz-finding" or case != "early"):
                    assert all(e["row"]["set_number"] == 4 for e in rows)
                    assert [e["row"]["reps"] for e in rows] == {
                        "eight": [6, 8],
                        "five": [6, 5],
                        "early": [6],
                        "six": [6, 6],
                    }[case]
                    if len(rows) == 2:
                        assert [e["row"]["rest_recorded_s"] for e in rows] == [None, 180]
                page.keyboard.press("Escape")
                dialog.wait_for(state="hidden")
                assert trigger.evaluate("n=>n===document.activeElement")
                landing["return_focus"] = trigger.evaluate("n=>getComputedStyle(n).outline")
                assert "solid" in landing["return_focus"]
                clicks.append(landing)
            assert not errors and ledger == web.ledger(local)
            assert (
                page.locator("[data-hz-review-model-calls]").get_attribute(
                    "data-hz-review-model-calls"
                )
                == "0"
            )
            result = dict(
                case=case,
                id=rid,
                media=stats,
                initial=first,
                clicks=clicks,
                read_only=True,
                browser=browser.version,
                model_calls=0,
            )
            (dest / "result.json").write_text(json.dumps(result, ensure_ascii=False))
            context.close()
            print(case, len(clicks), flush=True)


if __name__ == "__main__":
    pages, issued, months, out = [Path(arg).resolve() for arg in sys.argv[1:5]]
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(executable_path=os.environ["CHROME"])
        for case in sys.argv[5:] or ["eight", "five", "early", "six", "m01", "complex", "tired"]:
            inputs = (
                pages
                if case in {"eight", "five", "early", "six"}
                else issued
                if case == "m01"
                else months
            )
            probe(chromium, inputs, out, case)
        chromium.close()
