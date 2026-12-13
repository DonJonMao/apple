"""Trace the real local week → workout → week route in a synthetic, temporary database."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import chdir, closing
from datetime import datetime
from pathlib import Path

import monthly_report_v3_browser as reports
from decision_replay_419 import open_summary, save_report, screen
from playwright.sync_api import sync_playwright
from record_navigation_browser import expected, landing, snapshot, write
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import clocked, picture, read_issues, verify_review

import healthzip
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.integration.test_monthly_followup_handoff import CHECK, START, _save_state
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    seed_judgment_user,
    training_clock,
)
from tests.pretraining_fixture_419 import _history, inputs, scenario
from tests.sleep_strength_fixture import import_sleep
from tests.weekly_fixture import END

DAYS = ("2026-11-10", "2026-11-16", "2026-11-21", "2026-11-25")
DROP = ((8, 9, 10, 11), (13, 12, 10, 8), (10, 10, 10, 10))
BENCH_LEVEL = ((9, 8, 8, 8), (11, 11, 11, 11), (11, 11, 11, 11))
RANGES = {"bench_lower": (10, 12), "bench_ok": (7, 9)}
LOOP = ("dropTrue", "drop_original", "triple", "triple-desktop")
CASES = (*LOOP, *RANGES, "draft", "manual", "pain", "fatigue")
NEXT = "2026-12-06T12:00:00+08:00"


def clock_app(root, folder):
    """One loopback process handles both real UIs, with only business time simulated."""
    source = clocked(root, folder).read_text().split("exec(compile(")[0]
    script = reports.wrapper(folder, cutoff=END, period="week")
    guard = script.read_text()
    guard = guard[guard.index("model=importlib") :]
    guard = guard.replace(str(reports.ROOT / "app.py"), str(root / "app.py"))
    script.write_text(
        source + "import runpy,importlib,streamlit as st\n"
        "for name in ('analytics.workspace_summary','analytics.workspaces','workflows.period_report'):\n"
        "    importlib.import_module('healthzip.'+name).datetime=Clock\n" + guard
    )
    return script


def setup(repo, name):
    if name.startswith("triple"):
        spec = inputs("diverge")
        service = TrainingService(repo)
        with training_clock("2026-11-01T12:00:00+08:00"):
            for key, kind, *_ in EQUIPMENT.values():
                service.create_equipment(key, kind, equipment_id=key)
        for day, items in spec["sessions"].items():
            import_sleep(repo, datetime.fromisoformat(day + "T18:00:00+08:00"), 450)
            _history(service, day, items, spec)
        return spec
    if name in LOOP or name in RANGES:
        values = BENCH_LEVEL if name in RANGES else DROP
        seed_judgment_user(
            repo,
            publication_dates=DAYS,
            bench=values[0],
            incline=values[1],
            fly=values[2],
            incline_last_after=10,
        )
        change = {"load_value": 65} if name == "dropTrue" else {}
        if name in RANGES:
            low, high = RANGES[name]
            change = {"reps_min": low, "reps_max": high}
        return dict(
            dates=DAYS,
            values=values,
            rir=2,
            order=[BENCH, INCLINE, FLY],
            loads=[60, 20, 4],
            changed_plan=change,
            start=START,
            cutoff=CHECK,
            state={"fatigue": 0, "pain": "denied", "muscle": "chest"},
        )
    fixture = scenario(repo, "swapped" if name in {"manual", "draft"} else name, issue=False)
    return fixture["inputs"]


def begin(repo, name, spec):
    service = TrainingService(repo)
    if name in LOOP or name in RANGES:
        with training_clock(START):
            key = "synthetic-judgment-chest"
            if name.startswith("triple"):
                key = service.create_template(
                    "合成计划", spec["plan"], template_goals={"muscle_target_ids": [CHEST]}
                )["id"]
            session = service.start_session(template_id=key, started_at=START)
        if spec.get("changed_plan"):
            row = session["exercises"][0]["sets"][0]
            with training_clock("2026-12-05T17:01:00+08:00"):
                service.update_set_target(
                    row["set_uuid"],
                    {**row["planned"], **spec["changed_plan"]},
                    base_revision=row["revision"],
                )
        _save_state(repo, "2026-12-05T17:05:00+08:00", **spec["state"])
    (current,) = service.list_sessions(active_only=True)
    session = service.get_session(current["id"])
    order = spec.get("order") or [item["exercise_id"] for item in spec["plan"]]
    assert order == [act["catalog_id"] for act in session["exercises"]]
    return session


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def state(path):
    """Include all rows, original sets, plans, issued bytes and mutation receipts."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:

        def stamp(table):
            return digest(
                repr(db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()).encode()
            )

        db.row_factory = None
        facts = {
            table: stamp(table)
            for table in (
                "training_event",
                "training_session_exercise",
                "strength_session",
                "training_template_version",
                "training_recommendation",
                "joint_period_report",
            )
        }
        facts["sets"] = {
            r[0]: digest(repr(tuple(r)).encode())
            for r in db.execute("SELECT set_uuid,* FROM strength_set ORDER BY rowid")
        }
        db.row_factory = sqlite3.Row
        facts["events"] = [
            dict(row)
            for row in db.execute(
                "SELECT event_id,action,entity_id,status,recorded_at FROM training_event ORDER BY rowid"
            )
        ]
    return facts


def week(check, base, folder, output, at):
    output.mkdir()
    (folder / "instant.txt").write_text(at)
    page = check.page
    before = state(check.database)
    page.goto(base + "/?workspace=review&report_mode=week")
    button = page.get_by_role("button", name="生成当前周期复盘", exact=True)
    button.wait_for()
    screen(page, output, "entry")
    button.click()
    marker = page.locator("[data-hz-report-id]").first
    marker.wait_for(state="attached", timeout=120000)
    identity = marker.get_attribute("data-hz-report-id")
    frame = screen(page, output, "generated")
    with closing(Repository(check.database)) as repo:
        report = load_report(repo, identity)
        issued = save_report(repo, report, output)
    assert datetime.fromisoformat(issued["cutoff_time"]) == datetime.fromisoformat(at)
    assert datetime.fromisoformat(issued["created_at"]) == datetime.fromisoformat(at)
    assert (
        page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls")
        == "0"
    )
    disclosure = page.locator(".hz-signed-text > summary")
    if disclosure.count():
        assert page.locator("article.hz-decisions").is_visible()
        disclosure.click()
    for part, text in issued["observation_summary"]["brief"].items():
        if text:
            original = page.locator(f'[data-hz-brief="{part}"]')
            assert original.is_visible() and original.text_content() == text and text in report["markdown"]
    if disclosure.count():
        disclosure.click()
    assert frame["overflow"] <= 1
    ledger = reports.ledger(check.database)
    download = reports.download_report(page, report["markdown"], output / "generated.md")
    open_summary(page, base + "/?workspace=review&report=" + identity, identity)
    history = screen(page, output, "history")
    reopened = reports.download_report(page, report["markdown"], output / "history.md")
    assert ledger == reports.ledger(check.database)
    after = state(check.database)
    assert {k: v for k, v in before.items() if k != "joint_period_report"} == {
        k: v for k, v in after.items() if k != "joint_period_report"
    }
    write(
        output / "receipt.json",
        dict(
            id=identity,
            generated=frame,
            history=history,
            download=download,
            reopened=reopened,
            read_only=True,
            ledger=ledger,
        ),
    )
    return issued


def show_card(check, result, name):
    page = check.page
    review = check.testid("session-review")
    (signed,) = read_issues(check.database)
    assert review.get_attribute("data-review-id") == signed["review_id"]
    text = review.inner_text()
    result["first_card"] = text
    (check.output / "review.txt").write_text(text)
    with closing(Repository(check.database)) as repo:
        (row,) = repo.rows(
            "SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review'"
        )
    raw = row[0].encode()
    assert json.loads(raw)["review"] == signed
    (check.output / "issue.json.gz").write_bytes(gzip.compress(raw, mtime=0))
    result["issue_sha256"] = digest(raw)
    write(
        check.output / "signed.json",
        {
            k: signed.get(k)
            for k in (
                "schema_version",
                "review_id",
                "session_id",
                "plan_revision",
                "cutoff_time",
                "today_reading",
            )
        },
    )
    checks = result["checks"]
    checks["visible-signed-copy"] = verify_review(check, signed)
    if name in RANGES:
        low, high = RANGES[name]
        checks["range"] = f"{low}–{high}" in text and "8" in text and "60 kg" in text
        checks["compare"] = (
            ("2 次" in text and "下限" in text and "进阶" in text) if low == 10 else "内" in text
        )
    if name.startswith("drop"):
        checks["preserve-observation"] = all(
            t in text for t in ("上斜", "20 kg", "10→8", "实际休息", "前序")
        )
        checks["reassess"] = "回升" in text
        if name == "dropTrue":
            checks["plan-first"] = (
                "65 kg" in text
                and "核对本场安排" in text
                and text.index("65 kg") < text.index("\n核对本场安排")
                and check.testid("record-controls").locator("button").first.inner_text() == "核对本场安排"
                and check.testid("record-controls")
                .locator("button")
                .first.get_attribute("data-action")
                == "locate-action"
            )
    if name.startswith("triple"):
        checks["group-positions"] = all(x in text for x in ("10→12", "7→6", "7→5", "第 2", "第 3"))
    if name in {"pain", "fatigue"}:
        checks["safety"] = ("不适" if name == "pain" else "疲劳") in text.split("如实记录")[
            0
        ] and check.testid("record-controls").locator("button").first.get_attribute(
            "data-action"
        ) == "pre-state"
    views = {}
    for width, zoom in ((390, False), (1440, False), (320, False), (390, True)):
        suffix = str(width) + ("-150" if zoom else "")
        pic = picture(check, "review", width, zoom)
        views[suffix] = pic
        checks[suffix + "-reflow"] = (
            not pic["badControls"]
            and pic["width"] >= pic["scroll"]
            and pic["page_width"] >= pic["page_scroll"]
        )
        boxes = [
            box
            for key, box in pic["boxes"].items()
            if box["rendered"]
            and not (key == '[data-action="pre-state"]' and
                     check.testid("review-body").locator('[data-action="pre-state"]').count())
            and any(
                s in key
                for s in (
                    "review-headline",
                    "review-pair",
                    "review-later",
                    "review-safety",
                    "review-alert",
                    "review-action",
                    "review-brief",
                    "review-followup",
                    "review-body",
                    "review-reassessment",
                    "record-order",
                    "record-next",
                    "locate-action",
                    "pre-state",
                    "recent-sets",
                )
            )
        ]
        checks[suffix + "-unobstructed"] = all(
            a["right"] <= b["left"] + 1
            or b["right"] <= a["left"] + 1
            or a["bottom"] <= b["top"] + 1
            or b["bottom"] <= a["top"] + 1
            for i, a in enumerate(boxes)
            for b in boxes[i + 1 :]
        )
        if zoom:
            checks[suffix + "-zoom"] = (
                float(pic["boxes"]['[data-testid="review-headline"]']["font"][:-2]) > 24
            )
    write(check.output / "geometry.json", views)
    width, height = (1440, 900) if name.endswith("desktop") else (390, 844)
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(300)
    panel = check.testid("record-controls")
    panel.evaluate("el=>el.scrollIntoView({block:'center'})")
    page.wait_for_timeout(260)
    check.screenshot("controls.png")
    return signed


def inspect_history(check, result, session, name):
    checks = result["checks"]
    if name == "dropTrue":
        check.click("locate-action")
        check.page.wait_for_timeout(300)
        plan = check.testid("original-plan-" + session["exercises"][0]["id"])
        box = plan.bounding_box()
        checks["plan-visible"] = (
            "65 kg" in plan.inner_text() and 0 <= box["y"] < box["y"] + box["height"] <= 844
        )
        checks["locate-read-only"] = result["before"] == state(check.database)
        check.screenshot("plan.png")
    control = check.testid("session-review").locator('[data-action="recent-sets"]')
    if name.startswith("drop"):
        checks["view-caption"] = (
            "上斜" in control.inner_text() and "第 2 项" in control.inner_text()
        )
    check.click("recent-sets")
    panel = check.testid("recent-originals")
    refs = panel.locator("[data-source-id]").evaluate_all(
        "nodes=>nodes.map(n=>[n.dataset.sourceId,Number(n.dataset.revision),n.innerText])"
    )
    check.page.wait_for_timeout(260)
    check.screenshot("history.png")
    (check.output / "history.txt").write_text(panel.inner_text())
    result["history"] = {"instance": panel.get_attribute("data-instance-id"), "sources": refs}
    with closing(Repository(check.database)) as repo:
        for uid, rev, record in refs:
            row = TrainingService(repo).get_set(uid)
            assert row["revision"] == rev and uid in record and str(row["reps"]) in record
        if name.startswith("drop"):
            expect = session["exercises"][1]
            (prev,) = repo.rows(
                "SELECT set_uuid,revision FROM strength_set WHERE catalog_id=? AND ended_at LIKE '2026-11-25%'",
                (INCLINE,),
            )
            if name == "dropTrue":
                later = (
                    read_issues(check.database)[0]["today_reading"].get("later_observation") or {}
                )
                checks["secondary-signature"] = (
                    later.get("instance_id") == expect["id"]
                    and later.get("set_position") == 1
                    and later["records"][-1]["id"] == prev[0]
                    and later["records"][-1]["revision"] == prev[1]
                )
            checks["original-group"] = (
                result["history"]["instance"] == expect["id"]
                and refs[0][:2] == list(prev)
                and "原第 1 个工作组" in refs[0][2]
            )
        if name.startswith("triple"):
            checks["group-two"] = "原第 2 个工作组" in refs[0][2]
        if name in RANGES:
            first = session["exercises"][0]
            sources = repo.rows(
                "SELECT set_uuid,revision FROM strength_set WHERE catalog_id=? AND ended_at IS NOT NULL ORDER BY ended_at DESC LIMIT 3",
                (BENCH,),
            )
            checks["latest-three-in-recent"] = result["history"]["instance"] == first["id"] and all(
                tuple(rec) in {(ref, rev) for ref, rev, _ in refs} for rec in sources
            )
            current_plan = (
                read_issues(check.database)[0]["today_reading"].get("plan_comparison") or {}
            )
            checks["confirmed-range-references"] = (
                current_plan.get("set_uuid") == first["sets"][0]["set_uuid"]
                and current_plan["instance_id"] == first["id"]
                and current_plan["revision"] == first["sets"][0]["revision"]
                and [(row["id"], row["revision"]) for row in current_plan["records"]]
                == [tuple(rec) for rec in reversed(sources)]
            )
    check.click("history-back")
    checks["history-read-only"] = state(check.database) == result["before"]


def save(check, base, folder, result, exp, name):
    row = exp["set"]
    checks = result["checks"]
    load = 65 if name == "dropTrue" else 60
    (folder / "instant.txt").write_text("2026-12-05T17:14:00+08:00")
    check.fill_row(row, load=str(load), quantity="9", rir="2")
    checks["no-write-while-editing"] = state(check.database) == result["before"]
    check.click("complete-set", row)
    check.wait(
        lambda: check.testid("session-review").get_attribute("data-review-status") == "locked",
        "review locked",
    )
    check.screenshot("saved.png")
    signed = read_issues(check.database)
    result["after_confirm"] = after = state(check.database)
    before = result["before"]
    events = after["events"][len(before["events"]) :]
    changed = {k for k, v in after["sets"].items() if v != before["sets"].get(k)}
    checks["event-boundary"] = (
        [e["action"] for e in events]
        == ["close_session_pretraining_review", "edit_set", "workbench_command"]
        and events[1]["entity_id"] == row
        and all(e["status"] == "applied" for e in events)
    )
    checks["only-confirmed"] = changed == {row} and all(
        before[k] == after[k]
        for k in (
            "training_session_exercise",
            "training_template_version",
            "training_recommendation",
            "joint_period_report",
        )
    )
    actual = check.service_read(lambda s: s.get_set(row))
    write(check.output / "recorded.json", actual)
    checks["explicit-values"] = (
        actual["completion_state"] == "completed"
        and actual["reps"] == 9
        and actual["rir"] == 2
        and float(actual["load_value"]) == load
        and actual["load_unit"] == "kg"
    )
    checks["unchanged-plan"] = snapshot(check)["plan_revision"] == result["plan"]["plan_revision"]
    check.page.reload()
    check.wait(
        lambda: check.testid("session-review").get_attribute("data-review-status") == "locked",
        "locked after reload",
    )
    checks["locked"] = (
        signed == read_issues(check.database)
        and len(signed) == 1
        and not check.action("refresh-advice").count()
        and state(check.database) == after
    )
    session = check.active()
    coords = (1, 2) if name.startswith("triple") else (2, 1)
    result["next_focus"] = landing(
        check, "record-next", "locked-next", expected(session, *coords), checks
    )
    checks["locked-no-write"] = state(check.database) == after
    (folder / "instant.txt").write_text("2026-12-05T17:18:00+08:00")
    check.click("open-finish")
    check.click("confirm-end")
    check.wait(lambda: check.testid("training-detail").is_visible(), "finished")
    check.screenshot("finished.png")
    result["finished"] = done = state(check.database)
    checks["finish-boundary"] = [e["action"] for e in done["events"][len(after["events"]) :]] == [
        "update_session",
        "workbench_command",
    ]
    checks["later-sets-untouched"] = done["sets"] == after["sets"]
    report = week(check, base, folder, check.output / "next", NEXT)
    result["next_week"] = report["report_id"]
    current = [p for p in report["observation_summary"]["records"] if p["date"] == "2026-12-05"]
    checks["only-saved-in-next-week"] = (
        len(current) == 1
        and all(
            current[0][k] == v
            for k, v in {
                "id": row,
                "session_exercise_id": exp["instance"],
                "set_position": 1,
                "occurred_at": actual["ended_at"],
                "load": load,
                "load_unit": "kg",
                "value": 9,
                "rir": 2,
                "revision": actual["revision"],
            }.items()
        )
        and any(e["event_id"] == current[0]["source_event_id"] for e in events)
    )
    text = (check.output / "next/report.md").read_text()
    terms = ("第 2 个工作组", "第 3 个工作组") if name.startswith("triple") else ("上斜",)
    checks["still-open"] = all(
        any(t in line and "待观察" in line for line in text.splitlines()) for t in terms
    )
    first = result["prior_week"]
    open_summary(check.page, base + "/?workspace=review&report=" + first, first)
    reports.download_report(
        check.page,
        (check.output / "prior/report.md").read_text(),
        check.output / "prior/after-save.md",
    )
    checks["previous-signature-unmodified"] = read_issues(check.database) == signed


def exercise(root, browser, folder, out, name):
    db = folder / ".local/healthzip.sqlite3"
    with closing(Repository(db)) as repo:
        spec = setup(repo, name)
    write(out / "inputs.json", spec)
    checks = {}
    errors = []
    result = dict(
        case=name, synthetic=True, checks=checks, page_errors=errors, browser=browser.version
    )
    with isolated_app(root, folder, script=clock_app(root, folder)) as base:
        width, height = (1440, 900) if name.endswith("desktop") else (390, 844)
        ctx = browser.new_context(
            viewport={"width": width, "height": height}, timezone_id="Asia/Shanghai"
        )
        ctx.route(
            "http**/*",
            lambda route: (
                route.continue_() if route.request.url.startswith(base + "/") else route.abort()
            ),
        )
        page = ctx.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        check = BrowserCheck(page, db, out)
        try:
            if name in LOOP:
                result["prior_week"] = week(check, base, folder, out / "prior", END)["report_id"]
            with closing(Repository(db)) as repo:
                session = begin(repo, name, spec)
            (folder / "instant.txt").write_text(CHECK)
            page.goto(base + "/?workspace=strength")
            check.wait(lambda: check.testid("continue-training").is_visible(), "session")
            check.click("open-session")
            check.wait(
                lambda: (
                    check.testid("session-review").get_attribute("data-review-status") == "ready"
                ),
                "issued pretraining",
                timeout=90000,
            )
            result["before"] = state(db)
            result["plan"] = snapshot(check)
            exp = expected(session, 3 if name in {"manual", "draft"} else 1, 1)
            if name == "manual":
                check.click("toggle-card", exp["instance"])
                check.click("toggle-card", exp["instance"])
            elif name == "draft":
                check.row(exp["set"]).locator('[data-field="reps"]').fill("11")
                page.reload()
                check.wait(
                    lambda: (
                        check.testid("session-review").get_attribute("data-review-status")
                        == "ready"
                    ),
                    "reopen",
                )
            signed = show_card(check, result, name)
            if name in LOOP:
                checks["week-available"] = result["prior_week"] in json.dumps(signed)
            inspect_history(check, result, session, name)
            result["focus"] = landing(check, "record-next", "record", exp, checks)
            if name in {"manual", "draft"}:
                result["ordered"] = landing(
                    check, "record-plan", "record-plan", expected(session, 1, 1), checks
                )
            if name == "draft":
                checks["draft-not-overwritten"] = (
                    check.row(exp["set"]).locator('[data-field="reps"]').input_value() == "11"
                )
            result["after_navigation"] = state(db)
            checks["read-only"] = result["before"] == result["after_navigation"] and [
                signed
            ] == read_issues(db)
            if name in LOOP or name in RANGES:
                # A navigation receipt is checked against the input session in each layout.
                # Reopening after zoom clears the test-only CSS before saving real data.
                for w, zoom in ((320, False), (390, True)):
                    page.set_viewport_size({"width": w, "height": 844})
                    page.wait_for_timeout(260)
                    key = "record-390-150" if zoom else "record-320"
                    result[key] = landing(check, "record-next", key, exp, checks, zoom=zoom)
                    checks[key + "-no-write"] = state(db) == result["before"]
                page.set_viewport_size({"width": width, "height": height})
                page.reload()
                check.wait(
                    lambda: (
                        check.testid("session-review").get_attribute("data-review-id")
                        == signed["review_id"]
                    ),
                    "re-open original review",
                )
                checks["same-signed-review"] = [signed] == read_issues(db) and state(db) == result[
                    "before"
                ]
            if name in LOOP:
                result["handoff-entry"] = landing(
                    check, "record-next", "handoff-entry", exp, checks
                )
                save(check, base, folder, result, exp, name)
            checks["no-page-errors"] = not errors
            result["model_calls"] = int(
                page.locator("[data-hz-review-model-calls]").get_attribute(
                    "data-hz-review-model-calls"
                )
            )
            checks["zero-model"] = not result["model_calls"]
            return [k for k, v in checks.items() if not v]
        except Exception:
            page.screenshot(path=out / "error.png")
            (out / "error.txt").write_text(
                "\n".join(f.locator("body").inner_text() for f in page.frames)
            )
            (out / "error.log").write_text((folder / "synthetic-streamlit.log").read_text())
            raise
        finally:
            ctx.close()
            write(out / "receipt.json", result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    root = args.checkout.resolve()
    assert Path(healthzip.__file__).resolve().is_relative_to(root / "src")
    for key in list(os.environ):
        if key.startswith("HEALTHZIP_"):
            del os.environ[key]
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"
    output = args.output.resolve()
    failures = {}
    with sync_playwright() as pw:
        browser = reports.browser_launch(pw)
        for name in args.cases:
            out = output / name
            out.mkdir(parents=True)
            with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
                failures[name] = exercise(root, browser, Path(tmp), out, name)
            print(name, failures[name] or "ok", flush=True)
        browser.close()
    if not args.baseline:
        assert not any(failures.values()), failures


if __name__ == "__main__":
    main()
