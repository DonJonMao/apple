"""Offline exercise of both real training readers, synthetic SQLite and simulated clock only.

Run from the source root with PYTHONPATH=src:.  Use --baseline in the original
4.17 tree for the red controls.  The new checks are evaluated on both builds.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import time
from contextlib import chdir, closing
from pathlib import Path

from playwright.sync_api import sync_playwright
from strength_workbench_browser_check import BrowserCheck, isolated_app

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_monthly_followup_handoff import CHECK, START, _ready, _save_state
from tests.monthly_report_v3_fixture import plan_items, seed_monthly_v3
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    _items,
    seed_judgment_user,
    training_clock,
)

UP, DOWN, SAME = (10, 11, 12), (9, 8, 7), (8, 8, 8)
TRAJECTORIES = {"rise": (UP,) * 3, "fall": (DOWN,) * 3, "same": (SAME,) * 3,
                "mixed": (UP, DOWN, SAME)}
EXPECT = {"rise": "都提高", "fall": "都回落", "same": "持平", "mixed": "分化",
          "ordinary": "12、10、8", "follow": "8→10", "pain": "不适", "unclear": "疲劳", "duplicate": "8→10"}


def seed(repo, case):
    if case in {"follow", "pain", "duplicate"}:
        old, session = _ready(repo, load=65 if case == "pain" else 60, variant="repeat" if case == "duplicate" else None)
        if case != "duplicate":
            _save_state(repo, "2026-12-05T17:05:00+08:00", muscle="左胸", fatigue=3 if case == "pain" else 0,
                        pain="reported" if case == "pain" else "denied")
        return session, old["report_id"]
    if case == "ordinary":
        seed_monthly_v3(repo, "M01", with_plan=False)
        items = plan_items()
    else:
        bench, incline, fly = TRAJECTORIES.get(case, TRAJECTORIES["fall"])
        seed_judgment_user(repo, publication_dates=("2026-11-16", "2026-11-21", "2026-11-25"),
                           bench=bench, incline=incline, fly=fly)
        items = _items((BENCH, INCLINE, FLY), CHEST)
    service = TrainingService(repo)
    with training_clock(START):
        template = service.create_template("合成计划", items, template_goals={"muscle_target_ids": [CHEST]})
        session = service.start_session("练前核对", template_id=template["id"], template_version=template["version"],
                                        started_at=START)
    if case == "unclear":
        _save_state(repo, "2026-12-05T17:05:00+08:00", muscle="训练后这边紧", pain="reported", soreness=2, fatigue=3)
    return session, None


def clocked(root, folder):
    (folder / "instant.txt").write_text(CHECK)
    script = folder / "clocked_app.py"
    script.write_text(
        "from healthzip.training import service, session_review, semantics\n"
        "from healthzip.ui import training_bridge\n"
        "from datetime import datetime\nfrom pathlib import Path\n"
        "def now(): return Path('instant.txt').read_text()\n"
        "class Clock(datetime):\n"
        "    @classmethod\n"
        "    def now(cls, tz=None): return datetime.fromisoformat(now()).astimezone(tz)\n"
        "training_bridge.datetime = Clock\n"
        "service.timestamp = session_review.timestamp = lambda v=None: semantics.timestamp(v) if v is not None else now()\n"
        f"exec(compile(open({str(root/'app.py')!r}, encoding='utf-8').read(), 'app.py', 'exec'))\n"
    )
    return script


def read_issues(db):
    with closing(Repository(db)) as repo:
        return [json.loads(row[0])["review"] for row in repo.rows(
            "SELECT result_json FROM training_event WHERE action='issue_session_pretraining_review' ORDER BY rowid")]


def verify_review(check, saved):
    """Read both the actual entry target and the complete signed disclosure."""
    card = check.testid("session-review")
    today = saved["today_reading"]
    detail = card.get_by_test_id("review-signed")
    fields = ("headline", "action", "brief", "followup", "reason", "body")
    if not detail.count():
        return all(today[k] in card.inner_text() for k in fields if k != "reason" and today.get(k))
    summary = detail.locator(":scope > summary")
    summary.focus()
    check.page.keyboard.press("Enter")
    assert detail.evaluate("n=>n.open")
    signed = {k: detail.locator(f'[data-reading-key="{k}"]').inner_text() for k in fields if today.get(k)}
    check.page.keyboard.press("Enter")
    assert not detail.evaluate("n=>n.open")
    assert all(today[k] == v for k, v in signed.items())
    assert not today.get("reassess") or today["reassess"] in card.inner_text()
    first = card.locator('[data-action="record-next"]').first
    active = first.get_attribute("data-set-id") if first.count() else None
    groups = {g["set_uuid"]: g for g in today.get("groups", ())}
    main = groups.get(active)
    pair = card.get_by_test_id("review-pair")
    if main and main.get("panel") and main["points"]:
        assert pair.is_visible() and pair.get_attribute("data-instance-id") == main["instance_id"]
        assert pair.get_attribute("data-set-id") == active
        assert pair.get_attribute("data-revision") == str(main["revision"])
        prev = main["panel"]["previous"]
        if prev:
            assert pair.get_attribute("data-previous") == prev["id"]
            assert f'{prev["value"]:g} {prev["unit"]}' in pair.inner_text()
    for task in today.get("checks", ()):
        if task["set_uuid"] == active:
            assert task["sequence"] in card.inner_text()
            continue
        tile = card.locator(f'[data-testid="review-later"][data-set-id="{task["set_uuid"]}"]')
        parent = tile.locator('xpath=ancestor::details[@data-testid="review-other"]')
        if parent.count():
            assert parent.get_attribute("data-instance-id") == task["instance_id"]
            assert not parent.evaluate("n=>n.open")
            parent.locator(":scope > summary").press("Enter")
        assert tile.is_visible() and tile.get_attribute("data-instance-id") == task["instance_id"]
        assert task["sequence"] in tile.inner_text() and task["prompt"] in tile.inner_text()
        if parent.count():
            parent.locator(":scope > summary").press("Escape")
            assert not parent.evaluate("n=>n.open")
    return True


def picture(check, name, width, zoom=False):
    page = check.page
    height = 900 if width > 600 else 844
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(320)
    if zoom:
        # Enlarge every actual computed font, including fixed-px labels.
        for frame in (page.main_frame, check.frame):
            frame.evaluate("""() => {
              const selector = n => n===document.body?'body':selector(n.parentElement)+
                '> :nth-child('+([...n.parentElement.children].indexOf(n)+1)+')';
              const style = document.createElement('style');
              style.id='audit-150';
              style.textContent = [...document.body.querySelectorAll('*')].map(n=>
                selector(n)+'{font-size:'+parseFloat(getComputedStyle(n).fontSize)*1.5+
                'px !important}').join(' ');
              document.head.appendChild(style);
            }""")
    page.evaluate("document.querySelector('[data-testid=stMain]').scrollTo(0,0)")
    page.wait_for_timeout(190)
    file = f"{name}-{width}{'-150' if zoom else ''}.png"
    check.screenshot(file)
    frame = check.frame
    frame_top = frame.frame_element().bounding_box()["y"]
    geometry = frame.evaluate("""top => {
      const rect = el => {
        const r = el.getBoundingClientRect();
        return {top:top+r.top, bottom:top+r.bottom, left:r.left, right:r.right, text:el.innerText,
                disclosure:!!el.closest('details'), rendered:!!r.width && !!r.height,
                font:getComputedStyle(el).fontSize};
      };
      const selectors = ['[data-testid="session-review"]','[data-testid="review-headline"]',
         '[data-testid="review-pair"]','[data-testid="review-range"]','[data-testid="review-later"]',
         '[data-testid="review-alert"]','[data-testid="review-safety"]','[data-testid="review-action"]','[data-testid="review-brief"]','[data-testid="review-followup"]',
         '[data-testid="review-body"]','[data-action="locate-action"]','[data-action="new-draft"]',
         '[data-testid="record-order"]','[data-testid="review-reassessment"]',
         '[data-testid="review-today"]','[data-testid="review-target-performance"]',
         '[data-action="record-next"]','[data-action="recent-sets"]','[data-action="pre-state"]',
         '[data-testid="review-no-candidate"]','[data-testid="advice"]','[data-action="complete-set"]'];
      const boxes = {};
      selectors.forEach(key=>{const n=document.querySelector(key);
        if(n && n.getBoundingClientRect().height)boxes[key]=rect(n);});
      const badControls=[...document.querySelectorAll('button, input, summary, select')].filter(n=>{
        const r=n.getBoundingClientRect();
        return r.height && (r.left < -1 || r.right > innerWidth+1 || n.scrollWidth > n.clientWidth+1);
      }).map(n=>({name:n.getAttribute('aria-label')||n.innerText, width:n.clientWidth,scroll:n.scrollWidth}));
      return {width:document.documentElement.clientWidth, scroll:document.documentElement.scrollWidth,boxes,badControls};
    }""", frame_top)
    geometry["page_width"], geometry["page_scroll"] = page.evaluate(
        "[document.documentElement.clientWidth,document.documentElement.scrollWidth]")
    geometry["viewport"] = page.viewport_size
    geometry["sha256"] = hashlib.sha256((check.output / file).read_bytes()).hexdigest()
    geometry["file"] = file
    if zoom:
        for frame in (page.main_frame, check.frame):
            frame.evaluate("() => document.querySelector('#audit-150').remove()")
        page.wait_for_timeout(150)
    return geometry


def test_case(root, browser, out, case):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        db = folder / ".local/healthzip.sqlite3"
        with chdir(folder), closing(Repository(db)) as repo:
            session, report_id = seed(repo, case)
        with isolated_app(root, folder, script=clocked(root, folder)) as base:
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai")
            ctx.route("http**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(5000)
            check = BrowserCheck(page, db, out)

            def review():
                return check.testid("session-review")

            def ready():
                return review().get_attribute("data-review-status") == "ready"

            try:
                page.goto(base + "/?workspace=strength")
                check.wait(lambda: check.testid("continue-training").is_visible(), "active session")
                start = time.perf_counter()
                check.click("open-session")
                check.wait(ready, "asynchronous local facts")
                elapsed = time.perf_counter() - start
                old_id = review().get_attribute("data-review-id")
                saved, = read_issues(db)
                assert saved["review_id"] == old_id and saved["session_id"] == session["id"]
                items = saved["actions"]
                target = saved["target_performance"]["targets"][0]
                checks = {}
                result = {"case": case, "review_id": old_id, "report_id": report_id, "elapsed_to_ready_s": elapsed,
                          "direction": [action["direction"] for action in target["exercises"]], "checks": checks,
                          "errors": errors}
                text = review().inner_text()
                result["review"] = text
                checks["signed"] = verify_review(check, saved)
                signed_text = review().text_content()
                checks["specific_reading"] = EXPECT[case] in signed_text
                if case in {"unclear", "pain"}:
                    checks["no_conflicting_copy"] = "可沿用原计划" not in text and "疲劳" in text and "不适" in text
                (out / "reading.txt").write_text(check.frame.locator("body").inner_text())
                (out / "signed.json").write_text(json.dumps({
                    "review_id": old_id, "cutoff": saved["cutoff_time"], "version": saved.get("schema_version"),
                    "today": saved.get("today_reading"), "target": target,
                    "actions": [{k: a.get(k) for k in ("exercise_name", "instance_id", "original_plan",
                                "recent_reading", "local_applicability")} for a in items],
                }, ensure_ascii=False, indent=2))
                screens = result["review_screens"] = [picture(check, "review", w) for w in (390, 1440, 320)]
                screens.append(picture(check, "review", 390, True))
                visible = ['[data-action="record-next"]', '[data-testid="review-headline"]']
                if check.testid("review-signed").count():
                    if check.testid("review-pair").count():
                        visible.append('[data-testid="review-pair"]')
                    if check.testid("review-alert").count():
                        visible.append('[data-testid="review-alert"]')
                else:
                    visible.extend(['[data-testid="review-action"]', '[data-testid="review-followup"]'
                                    if saved["today_reading"].get("followup") else '[data-testid="review-brief"]'])
                checks["first_screen"] = all(
                    screen["boxes"].get(selector, {}).get("rendered")
                    and 0 <= screen["boxes"][selector]["top"] < screen["boxes"][selector]["bottom"]
                    <= screen["viewport"]["height"]
                    for screen in screens[:2] for selector in visible)
                page.set_viewport_size({"width": 390, "height": 844})
                page.reload()
                check.wait(lambda: ready() and review().get_attribute("data-review-id") == old_id, "same signed review")
                result["issues_after_reload"] = len(read_issues(db))
                assert result["issues_after_reload"] == 1
                if check.action("recent-sets").count():
                    first = check.action("recent-sets").first.get_attribute("data-id")
                    if first:
                        check.click("recent-sets", first)
                        shown = check.testid("recent-sets").first
                        result["first_jump"] = {"instance": first, "text": shown.inner_text(),
                            "records": shown.locator("[data-source-id]").evaluate_all(
                                "nodes=>nodes.map(n=>[n.dataset.sourceId,n.dataset.revision])")}
                        result["first_jump"]["screens"] = [picture(check, "first-jump", w) for w in (390, 1440)]
                        page.set_viewport_size({"width": 390, "height": 844})
                        destination = next(a for a in items if str(a["instance_id"]) == first)
                        records = destination["recent_reading"]["records"]
                        assert saved["today_reading"]["instance_id"] == first
                        position = saved["today_reading"].get("set_position")
                        focused = [p for p in records if p.get("position") == position] or records
                        latest = focused[-1]
                        checks["jump_to_actual"] = bool(result["first_jump"]["records"]) and (
                            result["first_jump"]["records"][0] in [
                                [str(ref), str(latest["revision"])] for ref in latest["record_refs"]])
                        check.click("history-back")
                first = items[0]["instance_id"]
                check.click("advice", first)
                result["advice"] = check.testid("advice").inner_text()
                (out / "advice.txt").write_text(result["advice"])
                result["advice_screens"] = [picture(check, "advice", w) for w in (390, 1440, 320)]
                result["advice_screens"].append(picture(check, "advice", 390, True))
                checks["advice_scope"] = not check.action("apply-review-option").count()
                if case in {"unclear", "pain"}:
                    checks["advice_scope"] &= ("可沿用原计划" not in result["advice"]
                        and "不适" in result["advice"] and "疲劳" in result["advice"])
                checks["width"] = all(row["width"] >= row["scroll"] and row["page_width"] >= row["page_scroll"]
                                      and not row["badControls"] for row in screens + result["advice_screens"])
                checks["actual_font_increase"] = (
                    float(screens[-1]["boxes"]['[data-testid="session-review"]']["font"].rstrip("px")) ==
                    1.5 * float(screens[0]["boxes"]['[data-testid="session-review"]']["font"].rstrip("px")))
                check.click("history-back")
                if case == "follow":
                    result["refresh_clock"] = "2026-12-05T17:11:00+08:00"
                    (folder / "instant.txt").write_text(result["refresh_clock"])
                    check.click("refresh-advice")
                    check.wait(lambda: ready() and review().get_attribute("data-review-id") != old_id, "refresh")
                    result["refreshed"] = review().inner_text()
                    result["refresh_screen"] = picture(check, "refresh", 390)
                    refreshed = read_issues(db)[-1]
                    checks["followup_retained"] = (
                        verify_review(check, refreshed)
                        and refreshed["today_reading"]["followup"] == saved["today_reading"]["followup"]
                        and "8→10" in review().text_content()
                    )
                    assert read_issues(db)[0] == saved
                if check.testid("review-detail").count():
                    detail = check.testid("review-detail")
                    detail.locator("summary").first.click()
                    result["detail"] = detail.inner_text()
                    (out / "detail.txt").write_text(result["detail"])
                    detail.locator("summary").first.click()
                if check.action("record-next").count():
                    next_btn = check.action("record-next").first
                    first_planned = session["exercises"][0]
                    instance_id = first_planned["id"]
                    uid = first_planned["sets"][0]["set_uuid"]
                    checks["plan_order"] = (next_btn.get_attribute("data-id") == str(instance_id)
                        and next_btn.get_attribute("data-set-id") == uid
                        and first_planned["exercise"]["name"] in next_btn.inner_text())
                    check.click("record-next")
                    check.wait(lambda: check.frame.evaluate("document.activeElement.dataset.set") == uid, "input focused")
                    assert check.testid("exercise-card-" + instance_id).locator(f'[data-set-id="{uid}"]').count() == 1
                    result["focus_set"] = {"instance": instance_id, "set": uid}
                    check.screenshot("record-390.png")
                    page.set_viewport_size({"width": 1440, "height": 900})
                    check.click("record-next")
                    check.wait(lambda: check.frame.evaluate("document.activeElement.dataset.set") == uid,
                               "desktop focused same row")
                    check.screenshot("record-1440.png")
                    page.set_viewport_size({"width": 390, "height": 844})
                    check.fill_row(uid, load="55", quantity="6", rir="2")
                    check.click("complete-set", uid)
                    check.wait(lambda: review().get_attribute("data-review-status") == "locked", "locked")
                    recorded = check.service_read(lambda svc: dict(svc.conn.execute(
                        "SELECT set_uuid,load_value,reps,rir,revision FROM strength_set WHERE set_uuid=?", (uid,)).fetchone()))
                    result["recorded"] = recorded
                    checks["recorded_locked"] = (float(recorded["load_value"]) == 55 and recorded["reps"] == 6
                        and not check.action("refresh-advice").count() and read_issues(db)[0] == saved)
                    result["locked"] = picture(check, "locked", 390)
                assert not errors, errors
                return result
            except Exception:
                page.screenshot(path=str(out / "failure.png"))
                (out / "failure.txt").write_text(str(errors) + "\n".join(f.locator("body").inner_text()
                    for f in page.frames) + (folder / "synthetic-streamlit.log").read_text())
                raise
            finally:
                ctx.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--chromium")
    parser.add_argument("--cases", nargs="+", choices=EXPECT, default=list(EXPECT))
    args = parser.parse_args()
    os.environ["no_proxy"] = os.environ["NO_PROXY"] = "localhost,127.0.0.1"
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium, headless=True, args=["--no-sandbox"])
        receipt = {"synthetic_only": True, "clock": CHECK, "model_calls": 0, "baseline": args.baseline,
                   "browser": browser.version, "cases": {}}
        cases = receipt["cases"]
        for name in args.cases:
            case = cases[name] = test_case(Path.cwd(), browser, output / name, name)
            print(name, case["direction"], case["checks"], flush=True)
            if "rise" in cases and "fall" in cases:
                receipt["opposite_screens_differ"] = (cases["rise"]["review_screens"][0]["sha256"]
                                                       != cases["fall"]["review_screens"][0]["sha256"])
            (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
        browser.close()
        if not args.baseline:
            assert all(all(case["checks"].values()) for case in cases.values()) and receipt.get("opposite_screens_differ", True)
            assert all(case["checks"].get("recorded_locked") and case["checks"].get("jump_to_actual")
                       for case in cases.values())


if __name__ == "__main__":
    main()
