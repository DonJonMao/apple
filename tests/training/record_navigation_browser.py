"""Exercise real workbench navigation against independent fixture plan coordinates.

Run from the working tree with PYTHONPATH=<checkout>/src:. only on synthetic data.
No browser route beyond the temporary loopback Streamlit instance is allowed.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import tempfile
from contextlib import chdir, closing
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import clocked, picture, read_issues, verify_review

import healthzip
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review import plan_revision
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_monthly_followup_handoff import CHECK, START, _clock, _save_state
from tests.muscle_judgment_fixture import BENCH, CHEST, _items, training_clock
from tests.pretraining_fixture_419 import scenario

STANDARD = {"swapped": "swapped", "usual": "opposing", "diverge": "diverge-plain",
            "signed": "diverge", "partial": "only_first", "pain": "pain", "fatigue": "fatigue", "load": "load",
            "manual": "swapped", "draft": "swapped", "sleep225": "sleep225", "sleep480": "sleep480",
            "sleep_missing": "sleep_missing", "rise32": "rise32", "down32": "down32"}
# One-based positions are specified against the INPUT sequence, including warmups.
SPECIAL = {"warmup": (1, 1), "after-warmup": (1, 2), "in-progress": (1, 1),
           "later-started": (1, 2), "skip": (1, 2), "delete": (1, 2),
           "free": None, "empty-draft": (1, 1), "duplicate": (1, 1), "double": (1, 1)}
CASES = [*STANDARD, *SPECIAL]
SIZES = ((390, False), (1440, False), (320, False), (390, True))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def receipt(out, name, report):
    text = report["markdown"]
    (out / f"{name}.md").write_text(text)
    write(out / f"{name}.json", {"id": report["report_id"], "version": report["version"],
        "created_at": report["created_at"], "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "summary": report["multi_period"].get("observation_summary")})


def seed(repo, name, out):
    if name in STANDARD:
        data = scenario(repo, STANDARD[name], issue=False)
        for report in data["reports"]:
            receipt(out, "prior", report)
        return data["inputs"], data["session"]
    service = TrainingService(repo)
    spec = {"case": name, "state": {"muscle": "chest", "pain": "denied", "fatigue": 0},
            "training_start": START, "cutoff": CHECK}
    with training_clock(START):
        if name in {"empty-draft", "free"}:
            session = service.start_session("自由训练", started_at=START)
            item = service.add_exercise(session["id"], BENCH, {}, populate_sets=False)
            if name == "empty-draft":
                service.add_set(item["id"], {"completion_state": "draft"})
            spec["plan"] = [{"exercise_id": BENCH, "drafts": int(name == "empty-draft")}]
        else:
            repeat = name in {"duplicate", "double"}
            plan = _items((BENCH, BENCH) if repeat else (BENCH,), CHEST)
            for n, item in enumerate(plan):
                identity = "fixture-bar-" + str(n + 1 if name == "double" else 1)
                if n == 0 or name == "double":
                    service.create_equipment("杠铃 " + "AB"[n], "barbell", equipment_id=identity)
                item["condition"]["equipment_instance_id"] = identity
                target = item["targets"]["sets"][0]
                if not repeat:
                    first = dict(target, set_type="warmup") if "warmup" in name else target
                    item["targets"]["sets"] = [first, target, target]
            template = service.create_template("原计划", plan, template_goals={"muscle_target_ids": [CHEST]})
            session = service.start_session("计划训练", template_id=template["id"], started_at=START)
            spec["plan"] = plan
    if name in {"skip", "delete", "in-progress", "later-started", "after-warmup"}:
        at = "2026-12-05T17:02:00+08:00"
        row = session["exercises"][0]["sets"][int(name == "later-started")]
        with training_clock(at):
            if name == "delete":
                service.delete_set(row["set_uuid"], base_revision=row["revision"])
            else:
                changes = {"completion_state": "in_progress", "started_at": at}
                if name == "skip":
                    changes = {"completion_state": "skipped"}
                if name == "after-warmup":
                    changes = {"completion_state": "completed", "load_value": 30, "load_unit": "kg", "reps": 6}
                service.edit_set(row["set_uuid"], changes, base_revision=row["revision"])
    _save_state(repo, "2026-12-05T17:05:00+08:00", **spec["state"])
    return spec, service.get_session(session["id"])


def snapshot(check):
    session = check.active()
    def fields(row, keys):
        return {key: row.get(key) for key in keys.split()}
    return {"session": fields(session, "id session_uuid revision template_id template_version session_status"),
            "plan_revision": plan_revision(session),
            "instances": [dict(**fields(inst, "id position catalog_id revision"),
                equipment=inst["condition"].get("equipment_instance_id"), name=inst["exercise"]["name"],
                sets=[fields(row, "set_uuid set_number set_type completion_state revision planned "
                    "started_at ended_at load_value load_unit reps rir deleted_at rest_recorded_s rest_recorded_method") for row in inst["sets"]])
                for inst in session["exercises"]],
            "events": check.service_read(lambda s: s.conn.execute("select count(*) from training_event").fetchone()[0])}


def expected(session, item, index):
    inst = session["exercises"][item - 1]
    row = inst["sets"][index - 1]
    assert row["session_exercise_id"] == inst["id"] and row["set_number"] == index
    return {"item": item, "list_index": index, "name": inst["exercise"]["name"], "instance": inst["id"],
            "set": row["set_uuid"], "type": row["set_type"], "basis": row["load_basis"],
            "equipment": inst["condition"].get("equipment_instance_id"),
            "role_number": index - sum(r["set_type"] == "warmup" for r in inst["sets"][:index - 1])}


def zoom_fonts(check):
    for frame in (check.page.main_frame, check.frame):
        frame.evaluate("""() => {
          const nodes = [...document.body.querySelectorAll('*')];
          const path = n => n===document.body ? 'body' : path(n.parentElement) +
              '> :nth-child('+([...n.parentElement.children].indexOf(n)+1)+')';
          const style = document.createElement('style');
          style.textContent = nodes.map(n=>path(n)+'{ font-size:'+
              parseFloat(getComputedStyle(n).fontSize)*1.5+'px !important }').join(' ');
          document.head.appendChild(style);
        }""")


def landing(check, action, name, exp, checks, *, zoom=False):
    # The expected row was resolved before the page opened. Compare actual
    # focused input and nearest exercise card, not a round trip via data-id.
    button = check.action(action).first
    caption = button.inner_text()
    label = button.get_attribute("aria-label") or caption
    key = f"{name}-"
    if zoom:
        zoom_fonts(check)
        check.page.wait_for_timeout(250)
    check.click(action)
    check.wait(lambda: check.frame.evaluate("!!document.activeElement.dataset.set"), "input focused")
    check.page.wait_for_timeout(300)
    info = check.frame.evaluate("""() => {
        const input = document.activeElement, row = input.closest('.set-block');
        const card = input.closest('.exercise-card');
        const context = row.querySelector('.record-context') || card.querySelector('.exercise-name');
        const rect = n => ({text:n.innerText, top:n.getBoundingClientRect().top,
          bottom:n.getBoundingClientRect().bottom, font:getComputedStyle(n).fontSize});
        const overflow = [...document.querySelectorAll('input,select,summary,button')].filter(n => {
          const r = n.getBoundingClientRect();
          return r.height && (r.left<-1 || r.right>innerWidth+1 || n.scrollWidth>n.clientWidth+1);
        }).map(n => n.getAttribute('aria-label')||n.innerText);
        return {instance:card.id.slice('exercise-card-'.length), set:input.dataset.set,
                focus:rect(input), context:rect(context), unit:row.querySelector('[data-field=load_unit]').value,
                width:document.documentElement.clientWidth, scroll:document.documentElement.scrollWidth, overflow};
    }""")
    top = check.frame.frame_element().bounding_box()["y"]
    for field in ("focus", "context"):
        for edge in ("top", "bottom"):
            info[field][edge] += top
    info.update(expected=exp, caption=caption, accessible_name=label)
    if exp:
        checks[key + "target"] = all(info[k] == exp[k] for k in ("instance", "set"))
        checks[key + "label"] = caption == label and exp["name"] in label and "组" in label
        if exp["type"] == "warmup":
            checks[key + "warmup"] = "热身" in label
        context = info["context"]["text"]
        checks[key + "action-context"] = (exp["name"] in context and f'第 {exp["item"]} 项' in context and
            (f'第 {exp["role_number"]} 个' + ("热身组" if exp["type"] == "warmup" else "工作组")) in context)
        if exp["equipment"] == "fixture-bar-1" and check.frame.locator(".exercise-card").count() == 2:
            checks[key + "equipment"] = "杠铃 A" in context and "杠铃 B" not in context and "第 1 项" in label
        checks[key + "units"] = ("单位待确认" in context and not info["unit"] and
            {"external_total_kg": "外部总重", "per_dumbbell_kg": "每只哑铃", "machine_setting": "器械刻度",
             "unknown": "口径待确认"}.get(exp["basis"], "口径待确认") in context)
    checks[key + "visible"] = all(0 <= info[k]["top"] < info[k]["bottom"] <= check.page.viewport_size["height"]
                                   for k in ("focus", "context"))
    checks[key + "reflow"] = info["scroll"] <= info["width"] and not info["overflow"]
    check.screenshot(name + ".png")
    return info


def save_and_follow(check, out, folder, before, exp, checks):
    row_id = exp["set"]
    (folder / "instant.txt").write_text("2026-12-05T17:14:00+08:00")
    check.fill_row(row_id, load="60", quantity="9", rir="2")
    check.click("complete-set", row_id)
    def status():
        return check.testid("session-review").get_attribute("data-review-status")
    check.wait(lambda: status() == "locked", "first work set locks the original review")
    after = snapshot(check)
    write(out / "after-confirm.json", after)
    changed = after["instances"][0]["sets"][0]
    checks["save-on-confirmation"] = (
        changed["set_uuid"] == row_id and changed["reps"] == 9 and changed["rir"] == 2
        and float(changed["load_value"]) == 60 and changed["load_unit"] == "kg" and changed["revision"] == 2
        and after["plan_revision"] == before["plan_revision"]
        and after["instances"][0]["sets"][1:] == before["instances"][0]["sets"][1:]
        and not check.action("refresh-advice").count())
    picture(check, "locked", 390)
    check.page.reload()
    check.wait(lambda: status() == "locked", "reopen locked session")
    checks["same-lock"] = snapshot(check) == after and len(read_issues(check.database)) == 1
    session = check.active()
    second = landing(check, "record-next", "locked-next", expected(session, 1, 2), checks)
    checks["locked-navigation-readonly"] = snapshot(check) == after
    (folder / "instant.txt").write_text("2026-12-05T17:18:00+08:00")
    check.click("open-finish")
    check.click("confirm-end")
    check.wait(lambda: check.testid("training-detail").is_visible(), "finish")
    checks["finished-readonly"] = not check.action("record-next").count()
    check.screenshot("finished.png")
    at = "2026-12-06T12:00:00+08:00"
    with chdir(folder), closing(Repository(check.database)) as repo:
        with patch("healthzip.workflows.period_report.datetime", _clock(at)):
            report = create_report(repo, {"cutoff_time": at, "timezone": "Asia/Shanghai", "selection_context": {}},
                                   period="week", knowledge_root=".local/knowledge")
        receipt(out, "next-week", report)
        checks["next-week-reopens"] = load_report(repo, report["report_id"])["markdown"] == report["markdown"]
        rows = read_multi_period(repo, report, fields=("observation_summary",))["observation_summary"]["records"]
        write(out / "next-week-rows.json", rows)
        checks["actual-returned"] = any(
            r["id"] == row_id and r["revision"] == changed["revision"] and r["value"] == 9
            and r["session_exercise_id"] == exp["instance"] and r["set_position"] == 1
            and r["occurred_at"] == changed["ended_at"] and r["load"] == 60 and r["load_unit"] == "kg"
            for r in rows)
        checks["no-false-order-change"] = not any(phrase in report["markdown"] for phrase in (
            "前序工作组数改变", "前序工作组数已变", "前序工作组已变"))
    return {"recorded": after, "locked": second, "next_report": report["report_id"]}


def rest_entry(check, out, exp, before, checks):
    page, uid = check.page, exp["set"]
    check.click("set-menu", uid)
    menu = check.action("set-details", uid)
    checks["rest-in-menu"] = "休息" in menu.inner_text()
    menu.evaluate("n => n.scrollIntoView({block:'center'})")
    page.wait_for_timeout(300)
    check.screenshot("more.png")
    menu.click()
    page.get_by_text(exp["name"] + " · 组详情").wait_for()
    section = page.get_by_test_id("stExpander").locator("summary").filter(has_text="余力")
    section.wait_for()
    section.evaluate("n => n.scrollIntoView({block:'center'})")
    page.wait_for_timeout(300)
    check.screenshot("details.png")
    checks["rest-in-details"] = "组前休息" in section.inner_text()
    section.click()
    field = page.get_by_label(re.compile("主动记录的组前休息秒数"))
    field.wait_for()
    page.wait_for_timeout(400)
    field.evaluate("n => n.scrollIntoView({block:'center',behavior:'instant'})")
    page.wait_for_timeout(400)
    check.screenshot("rest.png")
    text = page.locator("body").inner_text()
    unit = page.get_by_test_id("stSelectbox").filter(has_text="单位").first
    label = unit.evaluate("""n => [n.innerText, n.textContent, ...[...n.querySelectorAll('input')]
        .map(i => [i.value, i.placeholder, i.getAttribute('aria-label')].join(' '))].join(' ')""")
    (out / "details.txt").write_text(text)
    write(out / "unit.json", {"unit_control": label})
    checks["details-context"] = ("第 1 个工作组" in text and "单位待确认" in label)
    checks["rest-read-only"] = snapshot(check) == before
    field.fill("145")
    page.get_by_label(re.compile("主动休息记录方法")).fill("秒表")
    page.get_by_role("button", name="保存字段更正", exact=True).click()
    check.wait(lambda: check.service_read(lambda s: s.get_set(uid)["rest_recorded_s"]) == 145,
               "rest time saved")
    saved = snapshot(check)
    write(out / "rest-recorded.json", saved)
    initial = before["instances"][0]["sets"]
    actual = saved["instances"][0]["sets"]
    checks["rest-only"] = (saved["plan_revision"] == before["plan_revision"] and actual == [
        dict(row, rest_recorded_s=145, rest_recorded_method="秒表", revision=row["revision"] + 1)
        if row["set_uuid"] == uid else row for row in initial])
    page.get_by_role("button", name="← 返回训练工作台").click()
    check.wait(lambda: check.row(uid).is_visible(), "return to the same session")
    checks["same-set-on-return"] = snapshot(check) == saved


def verify_card(check, pic, saved):
    today = saved["today_reading"]
    if check.testid("review-signed").count():
        verify_review(check, saved)
        on_screen = ('[data-testid="review-headline"]', '[data-action="record-next"]')
        if not check.action("record-next").count():
            on_screen = (on_screen[0], '[data-action="new-draft"]')
        return all(0 <= pic["boxes"][k]["top"] < pic["boxes"][k]["bottom"] <= pic["viewport"]["height"]
                   for k in on_screen)
    for field in ("headline", "action", "brief", "followup", "body"):
        if not today.get(field):
            continue
        box = pic["boxes"].get(f'[data-testid="review-{field}"]')
        if not box or not box["rendered"] or today[field] not in box["text"]:
            return False
        if not 0 <= box["top"] < box["bottom"] <= pic["viewport"]["height"]:
            return False
    return all(0 <= box["top"] < box["bottom"] <= pic["viewport"]["height"]
               for key, box in pic["boxes"].items()
               if key in ('[data-action="record-next"]', '[data-action="new-draft"]'))


def exercise(root, browser, out, case):
    out.mkdir(parents=True, exist_ok=True)
    checks = {}
    errors = []
    result = {"case": case, "checks": checks, "errors": errors}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        db = folder / ".local/healthzip.sqlite3"
        with chdir(folder), closing(Repository(db)) as repo:
            spec, session = seed(repo, case, out)
            assert [i["catalog_id"] for i in session["exercises"]] == [i["exercise_id"] for i in spec["plan"]]
            coordinate = SPECIAL.get(case, (3, 1) if case in {"draft", "manual"} else (1, 1))
            exp = expected(session, *coordinate) if coordinate else None
            write(out / "inputs.json", dict(inputs=spec, expectation=exp))
        with isolated_app(root, folder, script=clocked(root, folder)) as base:
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai")
            ctx.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page = ctx.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(5500)
            check = BrowserCheck(page, db, out)
            def review():
                return check.testid("session-review")
            try:
                page.goto(base + "/?workspace=strength")
                check.wait(lambda: check.testid("continue-training").is_visible(), "current synthetic session")
                check.click("open-session")
                check.wait(lambda: review().get_attribute("data-review-status") in {"ready", "locked_without_review"},
                           "asynchronous review", timeout=90000)
                review_id = review().get_attribute("data-review-id")
                issues = read_issues(db)
                result["status"] = review().get_attribute("data-review-status")
                result["review_id"] = review_id
                if issues:
                    saved, = issues
                    assert saved["review_id"] == review_id
                    with closing(Repository(db)) as repo:
                        issues_raw = repo.rows("SELECT result_json FROM training_event "
                                               "WHERE action='issue_session_pretraining_review' ORDER BY rowid")
                    assert len(issues_raw) == 1 and json.loads(issues_raw[0][0])["review"] == saved
                    raw = issues_raw[0][0].encode()
                    (out / "issue.json.gz").write_bytes(gzip.compress(raw, mtime=0))
                    write(out / "issue-meta.json", {"source_sha256": hashlib.sha256(raw).hexdigest()})
                    write(out / "signed.json", {key: saved.get(key) for key in (
                        "review_id", "session_id", "session_uuid", "plan_revision", "cutoff_time",
                        "schema_version", "today_reading")} | {
                        "actions": [{key: action[key] for key in ("instance_id", "original_plan", "recent_reading")}
                                    for action in saved["actions"]]})
                initial = result["before"] = snapshot(check)
                if case == "manual":
                    check.click("toggle-card", exp["instance"])
                    check.click("toggle-card", exp["instance"])
                elif case == "draft":
                    check.row(exp["set"]).locator('[data-field="reps"]').fill("11")
                    page.reload()
                    check.wait(lambda: review().get_attribute("data-review-id") == review_id, "same review after reload")
                    checks["local-draft"] = check.row(exp["set"]).locator('[data-field="reps"]').input_value() == "11"
                (out / "reading.txt").write_text(check.frame.locator("body").inner_text())
                result["summary"] = review().inner_text()
                result["review"] = pic = picture(check, "review", 390)
                checks["initial-reflow"] = pic["width"] >= pic["scroll"] and not pic["badControls"]
                if issues:
                    checks["headline-and-action"] = verify_card(check, pic, saved)
                    why = check.frame.locator(".today-reading .review-reasons")
                    if case in {"swapped", "usual", "manual", "draft", "signed", "pain", "fatigue", "load"}:
                        checks["order-explained"] = False
                    if why.count():
                        card = check.testid("today-reading")
                        live = card.get_by_test_id("review-reassessment")
                        checks["reassessment"] = (live.is_visible() and live.evaluate("n => !n.closest('details')") and
                            saved["today_reading"]["reassess"] in live.inner_text() and live.inner_text() in result["summary"])
                        order = card.get_by_test_id("record-order")
                        order_text = order.inner_text() if order.is_visible() else ""
                        checks["live-order"] = (not order_text or (
                            order.evaluate("n => !n.closest('details')") and order_text in result["summary"]))
                        why.locator("summary").focus()
                        page.keyboard.press("Enter")
                        why_text = why.inner_text()
                        (out / "why.txt").write_text(why_text)
                        if case in {"manual", "draft"}:
                            checks["order-explained"] = "当前记录入口指向上斜哑铃卧推" in order_text
                        if case in {"swapped", "usual", "signed"}:
                            observed = "第 2 个工作组" if case == "signed" else "上斜哑铃卧推"
                            checks["order-explained"] = ("按计划先记录杠铃平板卧推第 1 组" in order_text and
                                                         f"轮到{observed}时再核对" in order_text)
                        if case in {"pain", "fatigue", "load"}:
                            checks["order-explained"] = not order_text
                        checks["reason"] = (saved["today_reading"]["reason"] in why_text and
                                            saved["today_reading"]["reassess"] not in why_text)
                        why.evaluate("n => n.scrollIntoView({block:'center'})")
                        page.wait_for_timeout(250)
                        check.screenshot("why.png")
                        page.keyboard.press("Enter")
                    else:
                        checks["reason"] = False
                if case in {"sleep225", "sleep480", "sleep_missing"}:
                    body = check.testid("review-body")
                    if body.locator("details > summary").count():
                        body.locator("details > summary").click()
                    # The current review names an absent reading instead of omitting the card.
                    absent = (body.count() == 1 and "暂无可确认的主睡眠记录" in body.inner_text()
                              and "中位数" not in body.inner_text() and "0 小时" not in body.inner_text()
                              and not saved["today_reading"]["sleep"]) if case == "sleep_missing" else False
                    checks["sleep"] = (absent if case == "sleep_missing" else
                        (body.count() == 1 and ("3 小时 45 分" if case == "sleep225" else "8 小时") in body.inner_text()
                         and "7 小时 30 分" in body.inner_text()))
                    detail = check.testid("review-detail")
                    detail.locator("summary").first.click()
                    detail.locator("summary").filter(has_text="训练前身体记录").first.click()
                    body_text = check.testid("advice-body-records").inner_text()
                    (out / "body.txt").write_text(body_text)
                    checks["display-units"] = "categorical" not in body_text and "ordinal" not in body_text
                    detail.locator("summary").first.click()
                if case in {"pain", "fatigue", "load"}:
                    checks["safety-before-entry"] = ({"pain": "不适", "fatigue": "疲劳", "load": "65 kg"}[case]
                        in result["summary"].split("记录杠铃")[0])
                    controls = review().locator(".review-links button").first
                    checks["safety-first-button"] = (controls.get_attribute("data-action") ==
                        ("locate-action" if case == "load" else "pre-state")
                        and "如实记录" in check.action("record-next").inner_text())
                    if case == "load" and check.action("locate-action").count():
                        check.click("locate-action")
                        page.wait_for_timeout(300)
                        plan = check.testid("original-plan-" + exp["instance"])
                        box = plan.bounding_box()
                        checks["plan-in-view"] = ("65 kg" in plan.inner_text() and 0 <= box["y"] and
                            box["y"] + box["height"] <= 844 and snapshot(check) == initial)
                        check.screenshot("check-plan.png")
                if case == "swapped":
                    machine = session["exercises"][1]
                    plan = machine["sets"][0]["planned"]
                    assert plan["load_unit"] == "level" and plan["load_value"] == 4
                    actual = check.testid("exercise-card-" + machine["id"])
                    level = actual.inner_text()
                    checks["machine-level"] = ("4 level" not in level and "第 4 档 × 10 次" in level and
                                               "第 4 档 × 8–12 次" in level and "本组计划：第 4 档" in level)
                    actual.evaluate("n => n.scrollIntoView({block:'center'})")
                    page.wait_for_timeout(300)
                    check.screenshot("machine.png")
                if case == "partial":
                    rest = check.testid("review-other")
                    assert rest.count() == 1 and not rest.evaluate("n=>n.open")
                    rest.locator(":scope > summary").press("Enter")
                    checks["partial-update"] = (all(fragment in result["summary"] for fragment in ("8→10", "9→7"))
                        and "8→6" in rest.inner_text() and "第 3 组" in rest.inner_text()
                        and rest.get_attribute("data-instance-id") == saved["actions"][0]["instance_id"])
                    rest.locator(":scope > summary").press("Escape")
                    assert not rest.evaluate("n=>n.open")
                if case in STANDARD:
                    check.click("recent-sets")
                    info = check.testid("recent-originals")
                    result["history"] = {"instance": info.get_attribute("data-instance-id"), "text": info.inner_text(),
                        "first_source": info.locator("[data-source-id]").first.get_attribute("data-source-id")}
                    check.screenshot("history.png")
                    (out / "history.txt").write_text(info.inner_text())
                    if case in {"swapped", "usual", "manual", "draft"}:
                        observed = 1 if case == "usual" else 2
                        checks["observation-preserved"] = session["exercises"][observed]["id"] == result["history"]["instance"]
                    if case in {"diverge", "signed"}:
                        checks["work-history"] = "原第 2 个工作组" in info.locator("[data-source-id]").first.inner_text()
                    check.click("history-back")
                    checks["read-only-history"] = snapshot(check) == initial
                if case == "free":
                    checks["creation-not-navigation"] = (not check.action("record-next").count() and
                                                          check.action("new-draft").count() == 1)
                    action = "new-draft" if checks["creation-not-navigation"] else "record-next"
                    result["focus"] = landing(check, action, "new-draft", None, checks)
                    created = check.active()["exercises"][0]["sets"]
                    checks["empty-draft"] = len(created) == 1 and created[0]["completion_state"] == "draft" and all(
                        created[0][key] is None for key in ("reps", "rir", "load_value", "load_unit"))
                else:
                    result["focus"] = landing(check, "record-next", "record-390", exp, checks)
                    result["after"] = snapshot(check)
                    checks["read-only-navigation"] = initial == result["after"] and issues == read_issues(db)
                    if case == "draft":
                        checks["not-overwritten"] = check.row(exp["set"]).locator('[data-field="reps"]').input_value() == "11"
                    if case in {"manual", "draft"}:
                        checks["back-to-plan"] = bool(check.action("record-plan").count())
                        if checks["back-to-plan"]:
                            result["plan"] = landing(check, "record-plan", "first-in-plan", expected(session, 1, 1), checks)
                            checks["plan-only-navigates"] = initial == snapshot(check)
                    if case in STANDARD and case not in {"manual", "draft"} or case in {"warmup", "double"}:
                        result["layouts"] = []
                        for width, zoom in SIZES[1:]:
                            pic = picture(check, "review", width, zoom)
                            suffix = f"{width}" + ("-150" if zoom else "")
                            if width == 1440 and issues:
                                checks["desktop-card"] = verify_card(check, pic, saved)
                            checks["reflow-" + suffix] = (pic["width"] >= pic["scroll"] and pic["page_width"] >=
                                                          pic["page_scroll"] and not pic["badControls"])
                            focus = landing(check, "record-next", "record-" + suffix, exp, checks, zoom=zoom)
                            result["layouts"].append({"screen":pic, "focus":focus})
                        page.reload()
                        check.wait(lambda: review().get_attribute("data-review-id") == review_id, "same signed review")
                        checks["reload"] = issues == read_issues(db)
                    if case == "empty-draft":
                        row = check.row(exp["set"])
                        row.locator('[data-field="load_unit"]').select_option("lb")
                        context = row.locator(".record-context")
                        checks["unit-local"] = (context.count() == 1 and "lb" in context.inner_text()
                                                 and snapshot(check) == initial)
                        check.screenshot("local-unit.png")
                    if case == "after-warmup":
                        rest_entry(check, out, exp, initial, checks)
                    if case == "signed":
                        result["handoff"] = save_and_follow(check, out, folder, initial, exp, checks)
                checks["no-page-errors"] = not errors
                write(out / "receipt.json", result)
                return [name for name, ok in checks.items() if not ok]
            except Exception:
                check.screenshot("failure.png")
                (out / "failure.txt").write_text(str(errors) + "\n".join(f.locator("body").inner_text() for f in page.frames))
                (out / "failure.log").write_text((folder / "synthetic-streamlit.log").read_text())
                write(out / "interrupted.json", result)
                raise
            finally:
                ctx.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True,type=Path)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--chromium")
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith("HEALTHZIP_AI_"):
            del os.environ[key]
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    root = args.checkout.resolve()
    assert Path(healthzip.__file__).resolve().is_relative_to(root / "src")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=args.chromium, args=["--no-sandbox"])
        out = args.output.resolve()
        failures = {}
        for name in args.cases:
            failures[name] = exercise(root, browser, out / name, name)
            print(name, failures[name] or "passed", flush=True)
            write(out / "summary.json", {"browser": browser.version, "synthetic": True,
                "real_model_calls": 0, "baseline": args.baseline, "failures": failures})
        browser.close()
    if not args.baseline:
        assert not any(failures.values()), failures


if __name__ == "__main__":
    main()
