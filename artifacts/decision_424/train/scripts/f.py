"""F. Follow an existing plan from the overview to the next two reports."""

from datetime import datetime
from pathlib import Path
from contextlib import closing
from copy import deepcopy
import sys, json, re
from playwright.sync_api import sync_playwright
from browser import app, web, write, Repository, read_issues
from tests.decision_fixture_421 import (
    inputs,
    history_session,
    training_clock,
    BENCH,
    INCLINE,
    FLY,
    import_sleep,
    EQUIPMENT,
    _save_state,
)
from training_option_browser import select
from flow_421_browser import save_time
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period
from decision_replay_419 import save_report
from record_navigation_browser import expected, zoom_fonts


def day(minute=0):
    return f"2026-12-14T17:{minute:02d}:00+08:00"


prior = "2026-12-06T21:00:00+08:00"


def setup(svc, name):
    i = inputs("A")
    with training_clock("2026-10-01T12:00:00+08:00"):
        for identity, kind, *_ in EQUIPMENT.values():
            svc.create_equipment(identity, kind, equipment_id=identity)
        if name == "series":
            for plan in i["plan"][:2]:
                plan["targets"]["sets"] *= 2
        template = svc.create_template(
            "本次安排", deepcopy(i["plan"]), template_goals={"muscle_target_ids": [i["target"]]}
        )
    dates = ["10-19", "10-26", "11-02", "11-09", "11-16", "11-23", "12-02"]
    pairs = [(12, 12), (11, 11), (10, 10), (8, 9), (9, 11), (10, 10), (11, 9)]
    records = []
    spec = []
    for date, pair, sleep in zip(dates, pairs, [455, 420, 440, 425, 460, 420, 450], strict=True):
        if name != "series" and date != "12-02":
            continue
        stamp = "2026-" + date
        if name == "series":
            import_sleep(svc.repo, datetime.fromisoformat(stamp + "T18:00:00+08:00"), sleep)
        entry = dict(
            day=stamp,
            sleep=sleep if name == "series" else None,
            sets={
                e: [
                    dict(reps=x, rir=2)
                    for x in (
                        [12]
                        if e == FLY
                        else pair
                        if name == "series"
                        else [10 if e == BENCH else 8]
                    )
                ]
                for e in [BENCH, INCLINE, FLY]
            },
        )
        spec.append(entry)
        records.extend(history_session(svc, entry, i["target"], i["history_rest"]))
    return dict(case=name, template=template, history=records, spec=spec)


def nav(c, dest):
    p = c.page
    mobile = p.get_by_role("button", name=re.compile("菜单 · "))
    if mobile.count() and mobile.first.is_visible():
        mobile.first.click()
        p.get_by_role("button", name=dest, exact=True).last.click()
        p.wait_for_timeout(400)
        p.keyboard.press("Escape")
    else:
        p.locator(".st-key-desktop_navigation").get_by_text(dest, exact=True).click()
    web.settled(p)


def publish(c, kind):
    p = c.page
    out = c.output / kind
    out.mkdir()
    if kind == "month":
        radio = p.get_by_text("本月", exact=True)
        if not radio.first.is_visible():
            settings = p.locator("summary").filter(has_text="报告设置")
            if not settings.first.is_visible():
                p.get_by_role("button", name="复盘", exact=True).last.click()
            if not radio.first.is_visible():
                settings.first.click()
        radio.first.click()
        web.settled(p)
        p.keyboard.press("Escape")
    control = p.get_by_role(
        "button", name="生成 2026-12 月报" if kind == "month" else "生成当前周期复盘", exact=True
    )
    control.first.wait_for()
    c.top()
    c.mark(kind + "-preview")
    before = web.ledger(c.database)
    control.first.click()
    article = p.locator(".hz-decisions[data-hz-report-id]")
    article.first.wait_for(timeout=90000)
    web.settled(p)
    rid = article.first.get_attribute("data-hz-report-id")
    c.top()
    c.mark(kind + "-result")
    with closing(Repository(c.database)) as repo:
        report = load_report(repo, rid)
        proof = save_report(repo, report, out)
        data = read_multi_period(
            repo, report, fields=("observation_summary", "raw_training_records")
        )
        write(out / "records.json.gz", data)
    assert report["period"] == ("month" if kind == "month" else "week")
    assert datetime.fromisoformat(report["cutoff_time"]) == datetime.fromisoformat(c.at), report[
        "cutoff_time"
    ]
    frozen = web.ledger(c.database)
    assert frozen["joint_period_report"] == before["joint_period_report"] + 1
    download = web.download_report(p, report["markdown"], out / "download.md")
    assert download["sha256"] == proof["sha256"] and frozen == web.ledger(c.database)
    assert (
        p.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == "0"
    )
    c.proof.setdefault("reports", {})[kind] = dict(
        id=rid, download=download, before=before, after=frozen
    )
    return data["observation_summary"]


def seed(c, case):
    if case == "series":
        c.page.goto(c.base)
        c.page.locator("footer.app-footer").wait_for()
        nav(c, "复盘")
        publish(c, "prior")
    with closing(Repository(c.database)) as repo:
        _save_state(repo, "2026-12-14T16:59:00+08:00", **inputs("A")["state"])
    c.clock(day())
    c.open()
    if case == "series":
        (issue,) = read_issues(c.database)
        assert c.proof["reports"]["prior"]["id"] in json.dumps(issue)
    c.click("record-next")
    c.mark("first-target")


def fill(c, i, j, t, reps, rest=None):
    uid = expected(c.session, i, j)["set"]
    load, unit = [("60", "kg"), ("20", "kg"), ("4", "level")][i - 1]
    c.clock(day(t))
    c.fill_row(uid, load=load, quantity=str(reps), rir="2", unit=unit)
    if rest is not None:
        c.row(uid).locator('[data-field="rest_recorded_s"]').fill(str(rest))
    key = f"e{i}-p{j}"
    c.mark(key + "-draft")
    c.click("complete-set", uid)
    c.status("locked")
    c.mark(key + "-receipt")
    row = c.service_read(lambda s: s.get_set(uid))
    assert (
        row["reps"] == reps
        and float(row["load_value"]) == float(load)
        and int(float(row["rir"])) == 2
    )
    assert row["completion_state"] == "completed" and row["load_unit"] == unit
    assert row["rest_recorded_s"] is None if rest is None else float(row["rest_recorded_s"]) == rest
    c.proof["steps"][key + "-receipt"]["row"] = row
    return uid


def run(b, case, width, root):
    folder = root / case
    timed = case == "timed"
    if timed:
        case = "series"
    with app(b, folder, width, lambda svc: setup(svc, case), prior) as c:
        seed(c, case)
        uid = fill(c, 1, 1, 5 if case != "partial" else 14, 12 if case == "series" else 8)
        if case == "series":
            focus = expected(c.session, 1, 2)["set"]
            state = c.proof["steps"]["e1-p1-receipt"]["frame"]
            if AFTER:
                assert state["focus"] == focus, state
            row = c.row(focus)
            text = row.inner_text()
            if AFTER:
                assert "60 kg" in text and "9 次" in text and "实际休息" in text, text
            assert row.locator('[data-field="reps"]').input_value() == ""
            second = fill(c, 1, 2, 10, 10, 185)
            if timed:
                for number, row, stamp in [(1, uid, day(4)), (2, second, day(9))]:
                    save_time(c, {"start": stamp, "rest": None}, "start" + str(number), row)
                    c.mark("start" + str(number) + "-saved")
        elif case == "compact":
            fill(c, 2, 1, 10, 9)
            fill(c, 3, 1, 14, 12)
        finish(c, case, uid)
    print("PASS", case, width, flush=True)


def extra(c, i, j, abort):
    p = c.page
    uid = expected(c.session, i, j)["set"]
    c.click("set-menu", uid)
    c.action("set-details", uid).click()
    box = p.get_by_role("textbox", name="实际完成次数", exact=True)
    box.wait_for()
    if abort:
        c.clock(day(14))
        select(p, "实际单位", "刻度")
        for label, value in [("重量 / 刻度", "4"), ("实际完成次数", "0")]:
            field = p.get_by_role("textbox", name=label, exact=True)
            field.fill(value)
            field.press("Tab")
            p.wait_for_timeout(500)
        select(p, "停止原因", "动作技术限制")
    name, state = ("失败尝试 / 中止", "aborted") if abort else ("跳过", "skipped")
    p.get_by_role("button", name=name, exact=True).click()
    check = lambda: c.service_read(lambda s: s.get_set(uid))
    c.wait(lambda: check()["completion_state"] == state)
    c.mark(state)
    row = check()
    if abort:
        assert row["reps"] == 0 and row["stop_reason"] == "technical_limit" and row["ended_at"]
    else:
        assert row["reps"] is None
    c.proof["steps"][state]["row"] = row
    c.back()


def finish(c, case, uid):
    p = c.page
    sid = c.session["id"]
    check = lambda: c.service_read(lambda s: s.get_session(sid))
    if case == "series":
        c.clock(day(11))
        extra(c, 2, 1, False)
        extra(c, 3, 1, True)
    c.clock(day(25))
    signed = read_issues(c.database)
    rows = check()["sets"]
    c.click("open-finish")
    c.mark("finish-check")
    c.click("confirm-end")
    c.wait(lambda: c.testid("training-detail").is_visible())
    done = check()
    assert done["sets"] == rows and read_issues(c.database) == signed
    write(c.output / "saved.json", done)
    c.mark("ended")
    c.top()
    c.mark("ended-top")
    if AFTER:
        result = c.testid("session-result")
        body = result.inner_text()
        assert all(t in body for t in ["17:00", "17:14", "17:25"]), body
        if case == "series":
            assert all(
                t in body for t in ["185 秒", "已跳过", "仍待记录", "中止", "动作受限", "多 1 次"]
            ), body
        elif case == "compact":
            assert (
                "少 2 次" in body
                and "多 1 次" in body
                and "持平" in body
                and "下次优先核对杠铃平板卧推" in body
            ), body
        else:
            assert body.count("仍待记录") == 2 and "少 2 次" in body, body
        last = result.locator("[data-result-set]").last
        last.scroll_into_view_if_needed()
        c.mark("ended-rows")
    c.click("home")
    c.wait(lambda: c.testid("strength-home").is_visible())
    c.mark("calendar")
    c.click("open-session", sid)
    c.wait(lambda: c.testid("training-detail").is_visible())
    c.top()
    c.mark("reopened")
    before = web.ledger(c.database)
    if AFTER:
        assert body == c.testid("session-result").inner_text()
        c.testid("session-result").locator(
            '[data-action="set-details"][data-id="' + uid + '"]'
        ).click()
        box = p.get_by_role("textbox", name="实际完成次数", exact=True)
        box.wait_for()
        assert int(box.input_value()) == (12 if case == "series" else 8)
        c.mark("actual")
        p.get_by_role("button", name="← 返回训练工作台").click()
        c.wait(lambda: c.testid("training-detail").is_visible())
        c.top()
        c.mark("back")
    assert (
        check()["sets"] == rows
        and read_issues(c.database) == signed
        and before == web.ledger(c.database)
    )
    c.clock(day(30))
    if case == "series":
        if AFTER:
            c.action("week-review").click()
        else:
            nav(c, "复盘")
        p.get_by_role("button", name="生成当前周期复盘", exact=True).first.wait_for()
        c.proof["preview"] = {"before": before, "after": web.ledger(c.database)}
        assert before == web.ledger(c.database)
        week = publish(c, "week")
        c.clock(day(35))
        month = publish(c, "month")
        assert check()["sets"] == rows and read_issues(c.database) == signed
        for period in [week, month]:
            records = period.get("records", [])
            days = {r["date"] for r in records}
            assert "2026-12-14" in days and not any(
                "2026-12-07" <= d < "2026-12-14" for d in days
            ), days
        with closing(Repository(c.database)) as repo:
            for key, review in c.proof["reports"].items():
                assert (
                    load_report(repo, review["id"])["markdown"]
                    == (c.output / key / "download.md").read_text()
                )


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    AFTER = sys.argv[2] == "after"
    width = int(sys.argv[3])
    with sync_playwright() as pw:
        b = web.browser_launch(pw)
        for case in sys.argv[4:]:
            run(b, case, width, out)
        b.close()
