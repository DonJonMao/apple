"""D. Single browser journey from overview, through correction, to frozen downloads."""

import sys, hashlib, json
from contextlib import closing
from pathlib import Path
from datetime import datetime
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train/scripts"))
from browser import app, write, web, Repository, read_issues
from f import nav, inputs, EQUIPMENT, training_clock, history_session, import_sleep, INCLINE
from healthzip.training.session_review import load_review
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period
from decision_replay_419 import save_report


def at(minute):
    return f"2026-11-29T20:{minute:02d}:00+08:00"


def setup(svc):
    spec = inputs("A")
    with training_clock("2026-10-01T12:00:00+08:00"):
        for identity, kind, *_ in EQUIPMENT.values():
            svc.create_equipment(identity, kind, equipment_id=identity)
        template = svc.create_template(
            "本次安排", spec["plan"], template_goals={"muscle_target_ids": [spec["target"]]}
        )
    history = []
    for entry in spec["history"]:
        if entry["sleep"]:
            import_sleep(
                svc.repo, datetime.fromisoformat(entry["day"] + "T18:00:00+08:00"), entry["sleep"]
            )
        history.extend(history_session(svc, entry, spec["target"], spec["history_rest"]))
    return dict(template=template, history=history)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def report(c, kind, old, uid, minute):
    p = c.page
    c.clock(at(minute))
    folder = c.output / kind
    folder.mkdir()
    period = "week" if kind == "week" else "month"
    generate = p.get_by_role(
        "button", name="生成当前周期复盘" if period == "week" else "生成 2026-11 月报", exact=True
    ).first
    web.settled(p)
    if not generate.is_visible():
        choice = p.get_by_role(
            "radio", name="本周" if period == "week" else "本月", exact=True
        ).first.locator("xpath=ancestor::label[1]")
        if not choice.is_visible():
            p.get_by_role("button", name="复盘", exact=True).first.click()
            p.wait_for_timeout(400)
            if not choice.is_visible():
                p.get_by_text("报告设置", exact=True).first.click()
        choice.click()
        web.settled(p)
        p.keyboard.press("Escape")
        web.settled(p)
    generate.wait_for()
    c.top()
    c.mark(kind + "-preview")
    before = web.ledger(c.database)
    generate.click()
    displayed = p.locator(".hz-decisions[data-hz-report-id]").first
    c.wait(
        lambda: (
            displayed.is_visible()
            and displayed.get_attribute("data-hz-report-id") not in [t["id"] for t in old.values()]
        ),
        kind,
        timeout=75000,
    )
    web.settled(p)
    rid = displayed.get_attribute("data-hz-report-id")
    c.top()
    c.mark(kind + "-signed")
    with closing(Repository(c.database)) as repo:
        doc = load_report(repo, rid)
        detail = read_multi_period(
            repo, doc, fields=("observation_summary", "raw_training_records")
        )
        save_report(repo, doc, folder)
        write(folder / "records.json.gz", detail)
    assert doc["period"] == period and datetime.fromisoformat(
        doc["cutoff_time"]
    ) == datetime.fromisoformat(c.at)
    (point,) = [r for r in detail["observation_summary"]["records"] if r["id"] == uid]
    assert (point["revision"], point["value"]) == ((3, 7) if kind == "new-month" else (2, 8)), point
    after = web.ledger(c.database)
    assert after["joint_period_report"] == before["joint_period_report"] + 1
    dl = web.download_report(p, doc["markdown"], folder / "download.md")
    assert (
        web.ledger(c.database) == after
        and p.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls")
        == "0"
    )
    old[kind] = dict(id=rid, point=point, download=dl, before=before, after=after)
    if kind != "new-month":
        with p.context.expect_page() as opened:
            p.get_by_role("link", name="打开这份冻结报告的链接").first.click()
        tab = opened.value
        tab.locator(".hz-decisions").first.wait_for(timeout=25000)
        p.bring_to_front()
        return tab


def run(b, out):
    with app(b, out, 390, setup, at(0)) as c:
        p = c.page
        seed = json.loads((out / "seed.json").read_text())
        (item,) = [
            x
            for x in seed["history"]
            if x["condition"]["exercise_id"] == INCLINE and x["ended_at"].startswith("2026-11-25")
        ]
        uid = item["set_uuid"]
        sid = item["session_id"]
        get = lambda: c.service_read(lambda svc: svc.get_set(uid))
        before = get()
        assert before["reps"] == 8 and before["revision"] == 2
        proof = c.proof
        proof["original"] = before
        docs = proof["reports"] = {}
        tabs = {}
        p.goto(c.base)
        p.locator("footer.app-footer").wait_for()
        c.mark("01-overview")
        nav(c, "复盘")
        for i, kind in enumerate(["week", "month"], 1):
            tabs[kind] = report(c, kind, docs, uid, i)
        c.clock(at(3))
        nav(c, "总览")
        p.get_by_role("button", name="开始训练", exact=True).first.click()
        c.wait(lambda: c.testid("strength-home").is_visible())
        c.click("open-plan")
        c.frame.locator("summary").filter(has_text="使用已有计划").click()
        c.frame.get_by_label("已有计划").select_option(label="本次安排")
        c.mark("02-plan")
        c.frame.get_by_role("button", name="开始计划训练").click()
        c.status("ready")
        c.top()
        c.mark("03-opening")
        active = c.active()
        (issue,) = read_issues(c.database)
        write(out / "opening.json.gz", issue)
        (action,) = [x for x in issue["actions"] if x["catalog_id"] == INCLINE]
        (prior,) = [x for x in action["history"]["records"] if x["set_uuid"] == uid]
        assert (prior["revision"], prior["reps"]) == (2, 8)
        proof["opening"] = prior
        c.testid("previous-actual-" + action["instance_id"]).scroll_into_view_if_needed()
        c.mark("04-prior")
        c.click("home")
        c.wait(lambda: c.testid("strength-home").is_visible())
        c.frame.locator('[data-action="select-date"][data-date="2026-11-25"]').click()
        c.wait(lambda: c.action("open-session", sid).is_visible())
        c.mark("05-calendar")
        c.click("open-session", sid)
        c.wait(lambda: c.testid("training-detail").is_visible())
        c.row(uid).scroll_into_view_if_needed()
        c.mark("06-original")
        c.click("set-menu", uid)
        c.click("edit-completed", uid)
        field = c.row(uid).locator('[data-field="reps"]')
        assert field.input_value() == "8"
        field.fill("7")
        c.mark("07-edit")
        assert get() == before
        c.clock(at(4))
        c.complete_row(uid)
        c.wait(lambda: get()["reps"] == 7)
        row = proof["corrected"] = get()
        assert (
            row["set_uuid"] == uid
            and row["revision"] == 3
            and row["ended_at"] == before["ended_at"]
            and row["started_at"] == before["started_at"]
        )
        c.mark("08-corrected")
        c.clock(at(5))
        nav(c, "复盘")
        report(c, "new-month", docs, uid, 6)
        stable = web.ledger(c.database)
        for kind, tab in tabs.items():
            tab.bring_to_front()
            tab.reload()
            rid = docs[kind]["id"]
            tab.locator('.hz-decisions[data-hz-report-id="' + rid + '"]').first.wait_for(
                timeout=30000
            )
            web.settled(tab)
            tab.screenshot(path=out / (kind + "-reopened.png"))
            (out / (kind + "-reopened.txt")).write_text(tab.get_by_test_id("stMain").inner_text())
            with closing(Repository(c.database)) as repo:
                original = load_report(repo, rid)
            repeat = web.download_report(tab, original["markdown"], out / kind / "reopened.md")
            assert repeat["sha256"] == docs[kind]["download"]["sha256"]
            docs[kind]["reopened"] = repeat
        with closing(Repository(c.database)) as repo:
            frozen = load_review(repo, active["id"], issue["review_id"])
            assert frozen == issue and read_issues(c.database) == [issue]
        assert stable == web.ledger(c.database) and get() == row
        proof["frozen_hash"] = digest(
            json.dumps(frozen, sort_keys=True, ensure_ascii=False).encode()
        )
        write(out / "opening-reopened.json.gz", frozen)
        proof["model_calls"] = 0
        print("PASS UI D", uid, prior["reps"], row["reps"], flush=True)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = web.browser_launch(pw)
        run(browser, Path(sys.argv[1]).resolve())
        browser.close()
