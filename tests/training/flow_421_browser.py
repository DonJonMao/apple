"""Rebuild 4.21 §9.2 with real, isolated Streamlit, Chromium and training services."""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import tempfile
from contextlib import chdir, closing
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import monthly_report_v3_browser as reports
from decision_replay_419 import open_summary
from flow_420_browser import DAYS, DROP, NEXT, clock_app, show_card, state, week
from playwright.sync_api import sync_playwright
from record_navigation_browser import expected, landing, snapshot, write
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import picture, read_issues

import healthzip
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_monthly_followup_handoff import CHECK, START, _save_state
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    _items,
    seed_judgment_user,
    training_clock,
)
from tests.pretraining_fixture_419 import _history
from tests.sleep_strength_fixture import import_sleep
from tests.weekly_fixture import END

CASES = ("third", "two", "gap", "opposed", "drop")
BRANCHES = ("first", "both")
COORDS = ((1, 1), (1, 2))
TARGETS = {"third": (60, 60, 55), "two": (60, 55, 50), "gap": (60, 60, 60)}
REPS = ((10, 10, 8), (10, 9, 8), (10, 8, 8))
EFFORT = ((0, 3, 2), (2, 2, 2), (3, 0, 2))


def spec_for(case, branch, *, extra_rest=False):
    order = (BENCH,) if case in TARGETS else (BENCH, INCLINE, FLY)
    plan = _items(order, CHEST)
    if case in TARGETS:
        target = plan[0]["targets"]["sets"][0]
        plan[0]["targets"]["sets"] = [deepcopy(target) for _ in range(3)]
    coords = COORDS if case in TARGETS else ((1, 1), (2, 1))
    changes = {
        "third": [(3, {"load_value": 55})],
        "two": [(2, {"load_value": 55}), (3, {"load_value": 50})],
        "gap": [(1, {"reps_min": 11, "reps_max": 13})],
        "drop": [(1, {"load_value": 65})],
        "opposed": [],
    }
    history = list(zip(*DROP, strict=True)) if case == "drop" else REPS
    if case == "opposed":
        history = [(8, 8, 8)] * 3
    efforts = EFFORT if case == "opposed" else [(2, 2, 2)] * len(history)
    inputs = {
        "case": case,
        "branch": branch,
        "template": plan,
        "changes": changes[case],
        "history": {
            day: {"reps": row, "rir": effort}
            for day, row, effort in zip(DAYS[-len(history) :], history, efforts, strict=True)
        },
        "prior": END,
        "next": NEXT,
        "today": START,
        "check": CHECK,
        "return_day": "2026-12-08",
        "state": {"fatigue": 0, "pain": "denied", "muscle": "chest"},
        "first": {
            "at": coords[0],
            "load": 65 if case == "drop" else 60,
            "reps": (9 if branch == "first" else 11)
            if case == "drop"
            else 8
            if case == "opposed"
            else 10,
            "rir": 3 if case == "opposed" else 2,
            "rest": None,
            "start": "2026-12-05T17:13:20+08:00",
            "end": "2026-12-05T17:14:00+08:00",
        },
        "later": {
            "at": coords[1],
            "load": 20 if case not in TARGETS else TARGETS[case][1],
            "reps": 8 if case == "opposed" else 10,
            "rir": 2,
            "rest": 185 if extra_rest or case not in ("third", "drop") else None,
            "start": "2026-12-05T17:17:20+08:00",
            "end": "2026-12-05T17:18:00+08:00",
        },
    }
    return inputs


def setup(repo, spec):
    if spec["case"] == "drop":
        seed_judgment_user(
            repo,
            publication_dates=DAYS,
            bench=DROP[0],
            incline=DROP[1],
            fly=DROP[2],
            incline_last_after=10,
        )
        return
    svc = TrainingService(repo)
    with training_clock("2026-11-01T12:00:00+08:00"):
        for key, kind, *_ in EQUIPMENT.values():
            svc.create_equipment(key, kind, equipment_id=key)
    for day, values in spec["history"].items():
        import_sleep(repo, datetime.fromisoformat(day + "T18:00:00+08:00"), 450)
        data = {BENCH: values["reps"]}
        if spec["case"] == "opposed":
            data = {ex: [8] for ex in (BENCH, INCLINE, FLY)}
        rows = _history(svc, day, data, dict(rir=2, reference_first=True))
        with training_clock(day + "T18:26:00+08:00"):
            for row, rir in zip(rows, values["rir"], strict=True):
                if rir != 2:
                    svc.edit_set(row["set_uuid"], {"rir": rir}, base_revision=row["revision"])


def open_session(check, base, folder, spec, day):
    with closing(Repository(check.database)) as repo:
        svc = TrainingService(repo)
        at = day + "T17:00:00+08:00"
        with training_clock(at):
            template = svc.create_template(
                "三组合成计划",
                deepcopy(spec["template"]),
                template_goals={"muscle_target_ids": [CHEST]},
            )
            session = svc.start_session(template_id=template["id"], started_at=at)
        with training_clock(day + "T17:01:00+08:00"):
            for index, patch in spec["changes"]:
                row = session["exercises"][0]["sets"][index - 1]
                svc.update_set_target(
                    row["set_uuid"], {**row["planned"], **patch}, base_revision=row["revision"]
                )
        _save_state(repo, day + "T17:05:00+08:00", **spec["state"])
        current = svc.get_session(session["id"])
    (folder / "instant.txt").write_text(day + "T17:10:00+08:00")
    check.page.goto(base + "/?workspace=strength")
    check.wait(lambda: check.testid("continue-training").is_visible(), "session")
    check.click("open-session")
    check.wait(
        lambda: check.testid("session-review").get_attribute("data-review-status") == "ready",
        "issued pretraining",
        timeout=90000,
    )
    return current


def group_details(check, result, signed, key):
    """Read the new disclosure on the first and following workout, without editing."""
    today = signed["today_reading"]
    rows = today.get("groups")
    if not rows:
        return
    plan = snapshot(check)
    card = check.testid("today-reading")
    section = card.get_by_test_id("review-groups")
    header = section.locator(":scope > summary")
    before = state(check.database)
    header.click()
    check.page.wait_for_timeout(300)
    observed = []
    for index, row in enumerate(rows):
        panel = section.get_by_test_id("review-group").nth(index)
        line = panel.locator(":scope > summary")
        line.evaluate("n=>n.scrollIntoView({block:'center',behavior:'instant'})")
        check.page.wait_for_timeout(250)
        line.click()
        panel.locator(":scope > p").first.wait_for()
        check.page.wait_for_timeout(210)
        instance_id = panel.get_attribute("data-instance-id")
        position = int(panel.get_attribute("data-position"))
        (instance,) = [i for i in plan["instances"] if i["id"] == instance_id]
        actual = instance["sets"][position - 1]
        refs = panel.locator("[data-source-id]").evaluate_all(
            "nodes=>nodes.map(n=>[n.dataset.sourceId,Number(n.dataset.revision),n.innerText])"
        )
        offered = [(p["id"], p["revision"]) for p in row["points"]]
        assert row["set_uuid"] == actual["set_uuid"] and row["revision"] == actual["revision"]
        assert row["set_position"] == position and row["instance_id"] == instance_id
        assert offered == [(identity, rev) for identity, rev, _ in refs]
        with closing(Repository(check.database)) as repo:
            for uid, revision, text in refs:
                source = TrainingService(repo).get_set(uid)
                assert source["revision"] == revision and uid in text, (
                    source["revision"],
                    revision,
                    uid,
                    text,
                )
                assert (
                    source["catalog_id"] == instance["catalog_id"]
                    and source["set_number"] == position
                )
                assert str(source["reps"]) in text and f"原第 {position} 个工作组" in text
        observed.append(
            {
                "set_uuid": row["set_uuid"],
                "revision": row["revision"],
                "text": panel.inner_text(),
                "refs": refs,
            }
        )
        if index == 1:
            line.evaluate("n=>n.scrollIntoView({block:'start',behavior:'instant'})")
            check.page.wait_for_timeout(280)
            check.screenshot(key + "-group.png")
        line.click()
        check.page.wait_for_timeout(250)
    header.click()
    write(check.output / (key + "-groups.json"), observed)
    result["checks"][key + "-groups-readonly"] = (
        before == state(check.database) and len(observed) == 3
    )


def originals(check, result):
    if not check.action("recent-sets").count():
        return
    check.click("recent-sets")
    panel = check.testid("recent-originals")
    refs = panel.locator("[data-source-id]").evaluate_all(
        "nodes=>nodes.map(n=>[n.dataset.sourceId,Number(n.dataset.revision),n.innerText])"
    )
    check.screenshot("history.png")
    (check.output / "history.txt").write_text(panel.inner_text())
    result["history"] = {"instance": panel.get_attribute("data-instance-id"), "sources": refs}
    with closing(Repository(check.database)) as repo:
        for uid, rev, record in refs:
            row = TrainingService(repo).get_set(uid)
            assert row["revision"] == rev and uid in record and str(row["reps"]) in record
    check.click("history-back")


def save_time(check, item, key, uid):
    """Enter a start time explicitly. The quick completion only stamps an end."""
    page = check.page
    check.click("set-menu", uid)
    check.action("set-details", uid).click()
    headers = page.get_by_test_id("stExpander").locator("summary")
    headers.filter(has_text="时间、特殊组").click()
    start = page.get_by_label(re.compile("实际开始时间（含时区）"))
    start.fill(item["start"])
    start.press("Tab")
    page.wait_for_timeout(300)
    if item["rest"] is not None:
        headers.filter(has_text="组前休息、余力").click()
        field = page.get_by_label(re.compile("主动记录的组前休息秒数"))
        field.fill(str(item["rest"]))
        page.get_by_label(re.compile("主动休息记录方法")).fill("秒表")
        field.focus()
        page.wait_for_timeout(300)
    check.screenshot(key + "-fields.png")
    page.get_by_role("button", name="保存字段更正", exact=True).click()
    check.wait(
        lambda: check.service_read(lambda s: s.get_set(uid)["started_at"]) == item["start"],
        "start saved",
    )
    page.get_by_role("button", name="← 返回训练工作台").click()
    check.wait(
        lambda: check.testid("session-review").get_attribute("data-review-status") == "locked",
        "lock after time entry",
    )


def save(check, folder, result, item, key, exp):
    uid = exp["set"]
    checks = result["checks"]
    before = state(check.database)
    (folder / "instant.txt").write_text(item["end"])
    check.fill_row(uid, load=str(item["load"]), quantity=str(item["reps"]), rir=str(item["rir"]))
    checks[key + "-draft"] = state(check.database) == before
    check.click("complete-set", uid)
    check.wait(
        lambda: check.testid("session-review").get_attribute("data-review-status") == "locked",
        "locked after save",
    )
    check.screenshot(key + "-saved.png")
    saved = check.service_read(lambda svc: svc.get_set(uid))
    write(check.output / (key + "-quick.json"), saved)
    save_time(check, item, key, uid)
    result[key + "_state"] = after = state(check.database)
    changed = {k for k, v in after["sets"].items() if v != before["sets"].get(k)}
    checks[key + "-only-confirmed"] = changed == {uid} and all(
        before[k] == after[k]
        for k in (
            "training_session_exercise",
            "training_template_version",
            "training_recommendation",
            "joint_period_report",
        )
    )
    edits = [e for e in after["events"][len(before["events"]) :] if e["action"] == "edit_set"]
    checks[key + "-events"] = len(edits) == 2 and all(
        e["entity_id"] == uid and e["status"] == "applied" for e in edits
    )
    actual = check.service_read(lambda svc: svc.get_set(uid))
    write(check.output / (key + "-actual.json"), actual)
    checks[key + "-actual"] = (
        actual["revision"] == saved["revision"] + 1
        and actual["completion_state"] == "completed"
        and actual["reps"] == item["reps"]
        and actual["rir"] == item["rir"]
        and float(actual["load_value"]) == item["load"]
        and actual["load_unit"] == "kg"
        and actual["started_at"] == item["start"]
        and actual["ended_at"] == item["end"]
        and actual["rest_recorded_s"] == item["rest"]
        and actual["rest_actual_s"] == (None if key == "first" else 200)
        and actual["rest_recorded_method"] == ("秒表" if item["rest"] else None)
    )
    checks[key + "-plan"] = snapshot(check)["plan_revision"] == result["plan"]["plan_revision"]
    check.page.reload()
    check.wait(
        lambda: check.testid("session-review").get_attribute("data-review-status") == "locked",
        "locked after reopen",
    )
    checks[key + "-lock"] = (
        len(read_issues(check.database)) == 1
        and not check.action("refresh-advice").count()
        and state(check.database) == after
    )
    return actual


def extra_layouts(check, result, exp, signed):
    page, checks = check.page, result["checks"]
    for width, zoom in ((1440, False), (320, False), (390, True)):
        page.set_viewport_size({"width": width, "height": 900 if width == 1440 else 844})
        page.wait_for_timeout(300)
        key = f"record-{width}" + ("-150" if zoom else "")
        result[key] = landing(check, "record-next", key, exp, checks, zoom=zoom)
        checks[key + "-no-write"] = (
            state(check.database) == result["before"]
            and snapshot(check)["plan_revision"] == signed["plan_revision"]
        )
    page.reload()
    check.wait(
        lambda: (
            check.testid("session-review").get_attribute("data-review-id") == signed["review_id"]
        ),
        "same signed review on reopen",
    )
    checks["layouts-no-reissue"] = [signed] == read_issues(check.database) and state(
        check.database
    ) == result["before"]


def route(check, base, folder, result, spec):
    checks, db, out = result["checks"], check.database, check.output
    result["prior_week"] = week(check, base, folder, out / "prior", END)["report_id"]
    session = open_session(check, base, folder, spec, START[:10])
    result["before"] = state(db)
    result["plan"] = snapshot(check)
    signed = show_card(check, result, "current")
    checks["week-available"] = result["prior_week"] in json.dumps(signed)
    group_details(check, result, signed, "review")
    originals(check, result)
    expected_first = expected(session, *spec["first"]["at"])
    if signed["today_reading"].get("groups") and spec["branch"] == "first":
        extra_layouts(check, result, expected_first, signed)
    result["first"] = landing(check, "record-next", "record", expected_first, checks)
    checks["navigation-readonly"] = result["before"] == state(db)
    actuals = [save(check, folder, result, spec["first"], "first", expected_first)]
    expected_later = expected(session, *spec["later"]["at"])
    result["later"] = landing(check, "record-next", "locked-next", expected_later, checks)
    checks["locked-nav-readonly"] = state(db) == result["first_state"]
    if spec["branch"] == "both":
        actuals.append(save(check, folder, result, spec["later"], "later", expected_later))
    final = state(db)
    (folder / "instant.txt").write_text("2026-12-05T17:22:00+08:00")
    check.click("open-finish")
    check.click("confirm-end")
    check.wait(lambda: check.testid("training-detail").is_visible(), "finished")
    check.screenshot("finished.png")
    check.click("home")
    check.wait(lambda: check.testid("strength-home").is_visible(), "calendar")
    result["finished"] = done = state(db)
    checks["no-implicit-save"] = done["sets"] == final["sets"] and read_issues(db) == [signed]
    report = week(check, base, folder, out / "next", NEXT)
    result["next_week"] = report["report_id"]
    current = {
        p["id"]: p for p in report["observation_summary"]["records"] if p["date"] == START[:10]
    }
    checks["next-week"] = len(current) == len(actuals) and all(
        all(
            current[row["set_uuid"]][k] == v
            for k, v in {
                "session_exercise_id": row["session_exercise_id"],
                "set_position": row["set_number"],
                "occurred_at": row["ended_at"],
                "load": float(row["load_value"]),
                "rest_seconds": row["rest_recorded_s"],
                "load_unit": "kg",
                "value": row["reps"],
                "rir": row["rir"],
                "revision": row["revision"],
            }.items()
        )
        and any(
            e["event_id"] == current[row["set_uuid"]]["source_event_id"]
            and e["entity_id"] == row["set_uuid"]
            for e in done["events"]
        )
        for row in actuals
    )
    first = result["prior_week"]
    open_summary(check.page, base + "/?workspace=review&report=" + first, first)
    reports.download_report(
        check.page, (out / "prior/report.md").read_text(), out / "prior/after-save.md"
    )
    checks["history-unchanged"] = (out / "prior/report.md").read_bytes() == (
        out / "prior/after-save.md"
    ).read_bytes()
    session2 = open_session(check, base, folder, spec, spec["return_day"])
    prior, current_card = read_issues(db)
    current_text = check.testid("session-review").inner_text()
    (out / "return.txt").write_text(current_text)
    with closing(Repository(db)) as repo:
        raw = repo.rows(
            "SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review' ORDER BY rowid"
        )[-1][0].encode()
    (out / "return.json.gz").write_bytes(gzip.compress(raw, mtime=0))
    write(out / "return-plan.json", snapshot(check))
    result["return"] = picture(check, "return", 390)
    checks["new-session"] = (
        prior == signed
        and signed["session_id"] != session2["id"] == current_card["session_id"]
        and current_card["review_id"]
        == check.testid("session-review").get_attribute("data-review-id")
        and current_card["today_reading"]["headline"] in current_text
        and result["next_week"] in json.dumps(current_card)
    )
    group_details(check, result, current_card, "return")
    before_return = state(db)
    result["return_focus"] = landing(
        check, "record-next", "return-record", expected(session2, 1, 1), checks
    )
    checks["return-readonly"] = before_return == state(db)


def exercise(root, browser, folder, out, spec):
    db = folder / ".local/healthzip.sqlite3"
    with closing(Repository(db)) as repo:
        setup(repo, spec)
    write(out / "inputs.json", spec)
    result = dict(synthetic=True, checks={}, page_errors=[], browser=browser.version)
    with isolated_app(root, folder, script=clock_app(root, folder)) as base:
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai"
        )
        ctx.route(
            "http**/*",
            lambda route: (
                route.continue_() if route.request.url.startswith(base + "/") else route.abort()
            ),
        )
        page = ctx.new_page()
        page.on("pageerror", lambda err: result["page_errors"].append(str(err)))
        check = BrowserCheck(page, db, out)
        try:
            route(check, base, folder, result, spec)
            result["checks"]["no-page-errors"] = not result["page_errors"]
            return [k for k, v in result["checks"].items() if not v]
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
    parser.add_argument("--branches", nargs="+", choices=BRANCHES, default=BRANCHES)
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument(
        "--extra-rest",
        action="store_true",
        help="Optional hand-entered rest control for third/drop",
    )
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
        for case in args.cases:
            for branch in args.branches:
                name = f"{case}-{branch}"
                out = output / name
                out.mkdir(parents=True)
                with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
                    failures[name] = exercise(
                        root,
                        browser,
                        Path(tmp),
                        out,
                        spec_for(case, branch, extra_rest=args.extra_rest),
                    )
                print(name, failures[name] or "ok", flush=True)
        browser.close()
    if not args.baseline:
        assert not any(failures.values()), failures


if __name__ == "__main__":
    main()
