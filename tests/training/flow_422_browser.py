"""Exercise signed A, the first work set and the following week in an isolated real app."""

from __future__ import annotations

import argparse
import os
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import monthly_report_v3_browser as reports
from flow_420_browser import clock_app, state, week
from flow_421_browser import save_time
from playwright.sync_api import sync_playwright
from pretraining_cases_browser_419 import persist
from record_navigation_browser import expected, landing, snapshot, write
from strength_workbench_browser_check import BrowserCheck, isolated_app
from training_reader_browser import picture, read_issues, verify_review

import healthzip
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from tests.decision_fixture_421 import build

NEXT = "2026-12-06T23:59:59+08:00"


def measure(check, name, width, zoom=False):
    pic = picture(check, name, width, zoom)
    assert not pic["badControls"], pic["badControls"]
    assert pic["width"] >= pic["scroll"] and pic["page_width"] >= pic["page_scroll"]
    return pic


def configured(check):
    return check.frame.evaluate("""() => {
        const doc=document.documentElement;
        const bar=getComputedStyle(document.querySelector('.topbar'));
        const button=getComputedStyle(document.querySelector('[data-action=record-next]'));
        return {...doc.dataset, bg:bar.backgroundColor, filter:bar.backdropFilter||'none',
                transition:button.transitionDuration, button:button.color, fill:button.backgroundColor};
    }""")


def appearance(check, theme, solid):
    before = state(check.database)
    page = check.page
    page.get_by_role("button", name="外观").click()
    page.get_by_text({"light": "浅色", "dark": "深色"}[theme], exact=True).last.click()
    check.wait(lambda: configured(check)["theme"] == theme, "embedded appearance")
    if (configured(check)["material"] == "solid") != solid:
        page.get_by_text("减少透明度", exact=True).last.click()
        check.wait(lambda: (configured(check)["material"] == "solid") == solid, "solid surfaces")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert not page.get_by_text("减少透明度", exact=True).last.is_visible()
    assert before == state(check.database)
    return configured(check)


def coordinates(check, data, key, group):
    """Open the exact chart point with the keyboard and match every cell to the saved set."""
    before = state(check.database)
    summary = check.testid(key)
    summary.focus()
    start = perf_counter()
    check.page.keyboard.press("Enter" if key == "review-pair" else "Space")
    table = summary.locator("..").locator("table")
    table.wait_for()
    elapsed = perf_counter() - start
    detail = summary.locator("..")
    rows = table.locator("tbody tr").evaluate_all("""nodes => nodes.map(r=>({
        ...r.dataset, values:[...r.cells].map(cell=>cell.innerText)
    }))""")
    assert len(rows) == len(group["points"]) == 3
    for row, point in zip(rows, group["points"], strict=True):
        raw = next(r for r in data["records"][point["date"]] if r["set_uuid"] == row["sourceId"])
        assert row["sourceId"] == point["id"]
        assert int(row["revision"]) == raw["revision"] == point["revision"]
        date, load, reps, rir = row["values"]
        assert point["date"][5:].replace("-", "/") in date and point["local_time"] in date
        assert raw["load_unit"] == "kg" and load == f"{float(raw['load_value']):g} kg"
        assert reps == f"{raw['reps']} 次" and rir == f"{raw['rir']:g} 次"
    detail.evaluate("n=>n.scrollIntoView({block:'start'})")
    check.page.wait_for_timeout(250)
    check.screenshot(key + ".png")
    content = detail.inner_text()
    if key == "review-later":
        assert (
            "时刻推算 200 秒" in content and "约定 180 秒" in content and "实际休息未填" in content
        )
    detail.locator("details > summary").last.click()
    assert all(row["sourceId"] in detail.inner_text() for row in rows)
    check.page.keyboard.press("Escape")
    assert detail.evaluate("n=>n.open && !n.querySelector('details[open]')")
    check.page.keyboard.press("Escape")
    assert summary.evaluate("n=>document.activeElement===n&&!n.parentElement.open")
    assert before == state(check.database)
    return {"table": rows, "text": content, "open_seconds": elapsed, "focus_returned": True}


def visual(check, data, result, review):
    card = review["today_reading"]
    assert verify_review(check, review)
    text = check.testid("session-review").inner_text()
    expected_copy = (
        "先记杠铃平板卧推",
        "稍后看上斜哑铃卧推",
        "合计外重 60 kg",
        "8–12 次",
        "11/25",
        "60 kg · 自报 RIR 2",
        "上次刚到今天计划下限",
        "热身如常再对照",
        "12→10→8 次",
        "每只 20 kg",
        "看能否回升",
        "少 25 分",
        "同源 4 晚中位数",
    )
    assert not [k for k in expected_copy if k not in text], text
    page = check.page
    for mode in ("review", "dark"):
        for width in (390, 1440):
            shot = result["screens"][f"{mode}-{width}"]
            for selector in (
                '[data-testid="review-headline"]',
                '[data-testid="review-pair"]',
                '[data-testid="review-later"]',
                '[data-action="record-next"]',
            ):
                box = shot["boxes"][selector]
                assert (
                    box["rendered"]
                    and 0 <= box["top"] < box["bottom"] <= shot["viewport"]["height"]
                ), (width, selector, box)
    page.emulate_media(color_scheme="light")
    for width, zoom in ((320, False), (320, True), (390, True)):
        result["screens"][f"{width}-{zoom}"] = measure(check, "review", width, zoom)
    page.set_viewport_size({"width": 844, "height": 390})
    page.wait_for_timeout(250)
    check.screenshot("landscape.png")
    assert check.frame.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(250)
    result["range"] = check.testid("review-range").evaluate("""n=>{
        const dot=n.querySelector('b').getBoundingClientRect(),band=n.querySelector('i').getBoundingClientRect();
        return {...n.dataset, dot:(dot.right+dot.left)/2, left:band.left, right:band.right};
    }""")
    scale = result["range"]
    assert scale["lower"] == scale["value"] == "8" and scale["upper"] == "12"
    assert abs(scale["left"] - scale["dot"]) < 1 and scale["right"] > scale["left"]
    for key, group in zip(("review-pair", "review-later"), card["groups"][:2], strict=True):
        result[key] = coordinates(check, data, key, group)
    body = check.testid("review-body")
    body.locator("summary").click()
    assert card["body"] in body.inner_text()
    assert all(
        x in body.inner_text()
        for x in card["sleep"]["current_source_ids"] + card["sleep"]["baseline_source_ids"]
    )
    body.evaluate("n=>n.scrollIntoView({block:'center'})")
    page.wait_for_timeout(250)
    check.screenshot("sleep.png")
    page.keyboard.press("Escape")
    for key, media in (
        ("contrast", {"contrast": "more"}),
        ("forced", {"forced_colors": "active"}),
        ("motion", {"reduced_motion": "reduce"}),
    ):
        page.emulate_media(
            color_scheme="light",
            contrast="no-preference",
            forced_colors="none",
            reduced_motion="no-preference",
        )
        page.emulate_media(**media)
        result["screens"][key] = measure(check, key, 390)
        result[key] = configured(check)
        if key == "motion":
            assert result[key]["transition"] == "0s"
        else:
            assert result[key]["filter"] == "none"
    page.emulate_media(color_scheme="light", reduced_motion="no-preference")
    check.action("pre-state").first.click()
    page.get_by_text("训练前状态（可选）", exact=True).first.wait_for()
    check.screenshot("check-state.png")
    page.get_by_role("button", name="← 返回训练工作台").click()
    check.wait(
        lambda: (
            check.testid("session-review").get_attribute("data-review-id") == review["review_id"]
        )
    )


def inputs(check, uid):
    return (
        check.row(uid)
        .locator("[data-field]")
        .evaluate_all("nodes => Object.fromEntries(nodes.map(n=>[n.dataset.field,n.value]))")
    )


def workout(check, base, folder, data, result, *, baseline=False, second=False):
    start = perf_counter()
    page, db, out = check.page, check.database, check.output
    page.goto(base + "/?workspace=strength")
    check.wait(
        lambda: check.testid("continue-training").is_visible(), "workout opened", timeout=60000
    )
    check.click("open-session")
    check.wait(
        lambda: check.testid("session-review").get_attribute("data-review-status") == "ready",
        "local reading",
        timeout=90000,
    )
    result["opening_seconds"] = perf_counter() - start
    (review,) = read_issues(db)
    initial = result["before"] = state(db)
    plan = snapshot(check)
    ids = {k: r["report_id"] for k, r in data["reports"].items()}
    result["sha256"] = persist(out, db, ids, review["review_id"])
    write(out / "reading.json", review["today_reading"])
    (out / "reading.txt").write_text(check.testid("session-review").inner_text())
    for mode, scheme in (("review", "light"), ("dark", "dark")):
        page.emulate_media(color_scheme=scheme)
        for width in (390, 1440):
            result["screens"][f"{mode}-{width}"] = measure(check, mode, width)
            if not baseline:
                result[mode] = configured(check)
                assert result[mode]["theme"] == scheme
    if not baseline and not second:
        visual(check, data, result, review)
    page.set_viewport_size({"width": 390, "height": 844})
    exp = expected(data["session"], 1, 1)
    uid = exp["set"]
    result["landing"] = landing(check, "record-next", "record", exp, result["checks"])
    result["initial"] = inputs(check, uid)
    assert all(not value for value in result["initial"].values())
    assert initial == state(db)
    if baseline:
        return
    row = check.row(uid)
    assert result["initial"]["rest_recorded_s"] == ""
    row.locator('[data-field="load_value"]').fill("60")
    row.locator('[data-field="load_unit"]').select_option("kg")
    row.locator('[data-field="reps"]').fill("10")
    partial = result["partial"] = inputs(check, uid)
    if not second:
        result["solid"] = appearance(check, "dark", True)
        assert result["solid"]["filter"] == "none"
        assert inputs(check, uid) == partial
        # Since 4.24 the matching set stays next to the actual fields, including on focus.
        row.locator('[data-field="reps"]').focus()
        prior = row.locator(".record-last").first
        assert prior.is_visible() and prior.get_attribute("data-source-set")
        assert "60 kg" in prior.inner_text() and "8 次" in prior.inner_text()
        assert "RIR 2" in prior.inner_text() and prior.get_attribute("data-revision")
        check.screenshot("partial.png")
        page.keyboard.press("Escape")
        assert inputs(check, uid) == partial
        result["restored"] = appearance(check, "light", False)
        page.reload()
        check.wait(
            lambda: (
                check.testid("session-review").get_attribute("data-review-id")
                == review["review_id"]
            )
        )
        assert check.action("record-next").first.get_attribute("data-set-id") == uid
        assert inputs(check, uid) == partial
    assert partial == {
        "load_value": "60",
        "load_unit": "kg",
        "reps": "10",
        "rir": "",
        "rest_recorded_s": "",
    }
    assert snapshot(check) == plan and state(db) == initial
    check.row(uid).locator('[data-field="rir"]').fill("2")
    check.screenshot("pre-save.png")
    for i in range(1 + int(second)):
        item = expected(data["session"], i + 1, 1)
        target = item["set"]
        if i:
            check.fill_row(target, load="20", quantity="10", rir="0")
            check.row(target).locator('[data-field="rest_recorded_s"]').fill("185")
            check.screenshot("rest185.png")
        minute = 14 + 4 * i
        stamp = f"2026-12-05T17:{minute:02}"
        (folder / "instant.txt").write_text(stamp + ":40+08:00")
        check.click("complete-set", target)
        check.wait(
            lambda: check.testid("session-review").get_attribute("data-review-status") == "locked"
        )
        check.screenshot(f"locked-{i}.png")
        save_time(check, {"start": stamp + ":00+08:00", "rest": None}, f"start-{i}", target)
        after = state(db)
        changed = {k for k, v in after["sets"].items() if initial["sets"].get(k) != v}
        assert changed == {expected(data["session"], n + 1, 1)["set"] for n in range(i + 1)}
        saved = check.service_read(lambda s: s.get_set(target))
        write(out / f"actual-{i}.json", saved)
        assert saved["reps"] == 10 and saved["rir"] == (0 if i else 2)
        assert saved["load_unit"] == "kg" and float(saved["load_value"]) == (20 if i else 60)
        assert saved["rest_recorded_s"] == (185 if i else None)
        assert saved["rest_recorded_method"] == ("manual" if i else None)
        assert saved["rest_actual_s"] == (200 if i else None)
        result[f"locked-{i}"] = landing(
            check, "record-next", f"next-{i}", expected(data["session"], i + 2, 1), result["checks"]
        )
    (folder / "instant.txt").write_text("2026-12-05T17:25:00+08:00")
    check.click("open-finish")
    check.click("confirm-end")
    check.wait(lambda: check.testid("training-detail").is_visible())
    check.screenshot("finished.png")
    result["finished"] = state(db)
    assert after["sets"] == result["finished"]["sets"] and read_issues(db) == [review]
    check.click("home")
    check.wait(lambda: check.testid("strength-home").is_visible())
    report = week(check, base, folder, out / "next", NEXT)
    result["next"] = report["observation_summary"]["brief"]
    with closing(Repository(db)) as repo:
        for period, identity in ids.items():
            assert load_report(repo, identity)["markdown"] == data["reports"][period]["markdown"]
    actions = report["observation_summary"]["actions"]
    write(out / "actions.json", actions)
    current = {
        p["id"]: p for p in report["observation_summary"]["records"] if p["date"] == "2026-12-05"
    }
    assert set(current) == changed
    assert (
        current[uid]["value"] == 10
        and current[uid]["rir"] == 2
        and current[uid]["rest_seconds"] is None
    )
    for i, activity in enumerate(data["session"]["exercises"]):
        (tracked,) = [a for a in actions if a["exercise_id"] == activity["catalog_id"]]
        if i == 0:
            assert (
                tracked["status"] == "observed_rise"
                and tracked["followup"]["before"] == 8
                and tracked["followup"]["after"] == 10
            )
        elif i == 1 and second:
            assert tracked["status"] == "observed_under_changed_conditions"
            point = current[activity["sets"][0]["set_uuid"]]
            assert point["rest_seconds"] == 185 and point["rir"] == 0
        else:
            assert tracked["status"] == "awaiting_observation" and not tracked.get("followup")
    assert "8→10" in (out / "next/report.md").read_text()
    assert "减弱" in result["next"]["finding"]
    result["previous_unchanged"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--second", action="store_true")
    args = parser.parse_args()
    root = Path(healthzip.__file__).resolve().parents[2]
    for key in list(os.environ):
        if key.startswith("HEALTHZIP_"):
            del os.environ[key]
    out = args.output.resolve()
    out.mkdir(parents=True)
    result = {
        "synthetic": True,
        "checks": {},
        "screens": {},
        "errors": [],
        "console": [],
        "remote": [],
    }
    with TemporaryDirectory() as tmp, chdir(tmp), sync_playwright() as pw:
        folder = Path(tmp)
        db = folder / ".local/healthzip.sqlite3"
        with closing(Repository(db)) as repo:
            data = build(repo, "A", issue=False)
            for key in ("inputs", "session", "records"):
                write(out / f"{key}.json", data[key])
            for key, report in data["reports"].items():
                (out / f"{key}.md").write_text(report["markdown"])
        with isolated_app(root, folder, script=clock_app(root, folder)) as base:
            browser = reports.browser_launch(pw)
            result["browser"] = browser.version
            ctx = browser.new_context(
                viewport={"width": 390, "height": 844}, timezone_id="Asia/Shanghai"
            )

            def route(request):
                if request.request.url.startswith(base + "/"):
                    request.continue_()
                else:
                    result["remote"].append(request.request.url)
                    request.abort()

            ctx.route("http**/*", route)
            page = ctx.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda err: result["errors"].append(str(err)))
            page.on(
                "console",
                lambda msg: result["console"].append(msg.text) if msg.type == "error" else None,
            )
            check = BrowserCheck(page, db, out)
            try:
                workout(
                    check, base, folder, data, result, baseline=args.baseline, second=args.second
                )
                assert all(result["checks"].values()), result["checks"]
                assert not result["errors"] and not result["console"]
            except Exception:
                page.screenshot(path=out / "error.png")
                (out / "error.txt").write_text(
                    "\n".join(f.locator("body").inner_text() for f in page.frames)
                )
                (out / "error.log").write_text((folder / "synthetic-streamlit.log").read_text())
                raise
            finally:
                write(out / "receipt.json", result)
                ctx.close()
                browser.close()


if __name__ == "__main__":
    main()
