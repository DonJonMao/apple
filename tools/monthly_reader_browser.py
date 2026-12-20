"""Exercise the shipped Streamlit month reader and download signed synthetic reports.

Run under the candidate checkout, or pass --checkout pointing at an earlier
git archive. Browser profiles, clocks and SQLite files are isolated by scenario.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from urllib.parse import urlencode

from playwright.sync_api import expect, sync_playwright

SCENARIOS = ("M01", "M04", "M06", "M07", "X06", "F01", "F05", "B05",
             "third_target_counterexample", "same_day_reversal", "B01")


def seed(database, case):
    from healthzip.db.repository import Repository
    from healthzip.training.service import TrainingService
    from healthzip.workflows.period_report import create_report
    from tests.integration.test_monthly_multibody_scope import _seed
    from tests.monthly_report_v3_fixture import (
        BENCH,
        CASES,
        CUTOFF,
        DAYS,
        _actual_session,
        append_monthly_v3_followup,
        import_sleep,
        seed_monthly_v3,
        training_clock,
    )
    from tests.muscle_judgment_fixture import (
        EQUIPMENT,
        seed_judgment_back_history,
        seed_judgment_user,
    )

    month, cutoff, select_plan = "2026-11", CUTOFF, False
    with closing(Repository(database)) as repo:
        if case == "third_target_counterexample":
            _seed(repo, case)
            select_plan = True
        elif case == "same_day_reversal":
            with training_clock("2026-10-01T00:00:00+08:00"):
                name, kind, *_ = EQUIPMENT[BENCH]
                TrainingService(repo).create_equipment(name, kind, equipment_id=name)
            for index, (day, hour, reps) in enumerate(((1, 8, 8), (2, 8, 9), (3, 8, 10), (3, 18, 7))):
                when = f"2026-11-{day:02d}"
                _actual_session(repo, when, {BENCH: reps}, (BENCH,), started_at=f"{when}T{hour:02d}:00:00+08:00",
                                event_suffix=f"-{index}")
        elif case == "B05":
            seed_judgment_user(repo, bench=(8, 8, 8, 9, 10, 12), incline=(8, 8, 12, 10, 9, 8), incline_last_after=10)
            seed_judgment_back_history(repo, days=("2026-10-20", "2026-10-27", "2026-11-03",
                                                  "2026-11-10", "2026-11-17", "2026-11-24"))
        elif case != "B01":
            select_plan = True
            source = {"F01": "M01", "F05": "M07", "X06": "M07", "failure": "M01"}.get(case, case)
            assert source in CASES
            initial = seed_monthly_v3(repo, source)
            if case == "X06":
                for day, minutes in zip(DAYS, [450] * 6 + [405, 375], strict=True):
                    import_sleep(repo, datetime.fromisoformat(day + "T18:00:00+08:00"), minutes,
                                 source="v3 合成主睡眠手表", namespace="v3-synthetic-sleep-exporter")
            if case in {"F01", "F05"}:
                # Also support archived checkouts without the report_clock fixture.
                with patch("healthzip.workflows.period_report.datetime", wraps=datetime) as clock:
                    clock.now.return_value = datetime.fromisoformat(CUTOFF).astimezone(timezone.utc)
                    create_report(repo, initial["analysis"], period="month", report_month=month,
                                  knowledge_root=database.parent / "missing-library")
                if case == "F05":
                    baseline = initial["sessions"]["2026-11-25"]["records"][BENCH]
                    with training_clock("2026-12-01T12:00:00+08:00"):
                        TrainingService(repo).edit_set(baseline["set_uuid"],
                            {"reps": 6, "pain_flag": True, "quality_status": "technique_limited"},
                            base_revision=baseline["revision"], event_id="check-baseline-correction")
                append_monthly_v3_followup(repo, bench=10)
                month, cutoff = "2026-12", "2026-12-03T00:00:00+08:00"
    return month, cutoff, select_plan


def signed_prose(page):
    if page.locator(".hz-signed-text:not([open])").count():
        page.locator(".hz-signed-text > summary").click()


def check_chart(page, summary, markdown):
    article=page.locator("article.hz-decisions")
    raw=json.loads(article.get_attribute("data-hz-view"))
    assert all(raw[k]==value for k,value in summary["graph"].items())
    assert raw["brief"]==summary["brief"]
    for part,line in raw["brief"].items():
        assert page.locator(f'[data-hz-brief="{part}"]').text_content()==line and line in markdown
    scope=raw["scopes"][0]
    mode="last" if raw["period"]=="week" else "month"
    assert article.locator("h2").inner_text()==scope["titles"][mode]
    assert article.locator(".hz-safety").is_visible() and article.locator(".hz-step").is_visible()
    assert article.locator(".hz-week-row" if mode=="last" else ".hz-track").count()==len(scope["rows"] if mode=="last" else scope["tracks"])
    assert article.evaluate("e=>e.scrollWidth<=e.clientWidth+1")


def geometry(page):
    page.get_by_test_id("stMain").evaluate("e=>e.scrollTo(0,0)")
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
    return page.evaluate("""()=>{
      const main=document.querySelector('[data-testid=stMain]');
      const boxes={};
      for (const e of document.querySelectorAll('[data-hz-monthly-first-finding],[data-hz-brief],h3')){
        const name=e.dataset.hzBrief || (e.dataset.hzMonthlyFirstFinding?'finding':e.textContent.trim());
        if(!e.dataset.hzBrief && name!=='finding' && name!=='下一步')continue;
        const {x,y,right,bottom,width,height}=e.getBoundingClientRect();
        boxes[name]={x,y,width,height,bottom,text:e.innerText,font_px:parseFloat(getComputedStyle(e).fontSize),
                     visible:x>=0 && y>=0 && right<=innerWidth+1 && bottom<=innerHeight && width>0 && height>0};
      }
      return {width:innerWidth,height:innerHeight,boxes,
        overflow:Math.max(document.documentElement.scrollWidth,document.body.scrollWidth,main.scrollWidth)-innerWidth};
    }""")


def read(page, database, output, width, *, generated=False):
    from monthly_report_v3_browser import download_report, settled

    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import load_report

    marker = page.locator("[data-hz-report-id]").first
    marker.wait_for(state="attached", timeout=90000)
    settled(page)
    identity = marker.get_attribute("data-hz-report-id")
    assert page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == "0"
    with closing(Repository(database)) as repo:
        signed = load_report(repo, identity)
    summary = (signed.get("multi_period") or {}).get("observation_summary") or {}
    details = {"id": identity, "version": summary.get("version"), "geometry": geometry(page)}
    path = output / f"{width}-{'generated' if generated else 'first-screen'}.png"
    page.screenshot(path=path)
    path.with_suffix(".txt").write_text(page.get_by_test_id("stMain").inner_text())
    if summary.get("graph"):
        check_chart(page, summary, signed["markdown"])
    elif brief := summary.get("brief"):
        boxes = details["geometry"]["boxes"]
        assert details["geometry"]["overflow"] <= 1
        for part, line in brief.items():
            if line and part in {"finding", "action", "safety", "update", "body"}:
                assert boxes[part]["text"] == line and line in signed["markdown"], (part, line, boxes)
                assert boxes[part]["font_px"] >= 16 and boxes[part]["visible"], (part, boxes[part])
    details["download"] = download_report(page, signed["markdown"],
                                          output / f"{width}-{'generated-' if generated else ''}download.md")
    return details


def inject_failure(script):
    """Local controlled failure after the real job has committed its fact ID."""
    fixture = """
from healthzip.ui import health_explanation
from healthzip.workflows import period_report
class SyntheticAuthorization:
 def identity(self):
  return 'controlled-failure'
 def allowed(self):
  return True
health_explanation.muscle_judgment_request=SyntheticAuthorization
if not hasattr(period_report,'synthetic_real_writer'):
 period_report.synthetic_real_writer=period_report.create_report
 def fail_explanation(*args,**kwargs):
  if kwargs.get('judgment_request') is not None:
   import time
   time.sleep(3)
   raise RuntimeError('controlled second stage failure')
  return period_report.synthetic_real_writer(*args,**kwargs)
 period_report.create_report=fail_explanation
"""
    script.write_text(script.read_text().replace("runpy.run_path(", fixture + "\nrunpy.run_path("))


def failure_receipt(page, database, output, width, started):
    from monthly_report_v3_browser import settled

    from healthzip.db.repository import Repository
    from healthzip.workflows.period_report import load_report

    preview = page.locator("[data-hz-fact-preview]")
    preview.wait_for()
    identity = preview.get_attribute("data-hz-fact-preview")
    with closing(Repository(database)) as repo:
        report = load_report(repo, identity)
    receipt = {"button_to_facts_seconds": perf_counter() - started, "id": identity}
    for stage in ("pending", "failed"):
        if stage == "failed":
            page.get_by_text("综合解释未完成，已保存的事实版仍可阅读和下载。", exact=True).wait_for()
            settled(page)
        else:
            expect(page.get_by_text("事实版已保存，正在生成综合解释。", exact=True)).to_be_visible()
        summary=report["multi_period"]["observation_summary"]
        if summary.get("graph"):
            check_chart(page, summary, report["markdown"])
        else:
            for part, line in summary["brief"].items():
                assert preview.locator(f'[data-hz-brief="{part}"]').inner_text() == line
        receipt[stage] = geometry(page)
        page.screenshot(path=output / f"{width}-{stage}.png")
        download = page.get_by_role("button", name="下载已保存的事实版", exact=True)
        with page.expect_download() as event:
            download.click()
        path = output / f"{width}-{stage}.md"
        event.value.save_as(path)
        assert path.read_bytes() == report["markdown"].encode()
        receipt[stage]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    receipt["failure_seen_seconds"] = perf_counter() - started
    page.reload()
    expect(page.locator("[data-hz-fact-preview]")).to_have_attribute("data-hz-fact-preview", identity)
    settled(page)
    assert page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls") == "0"
    return receipt


def drill(page, identity, database, output, width):
    """Open production links from the keyboard and compare exact frozen refs."""
    from monthly_report_v3_browser import saved_summary, settled

    from tests.muscle_judgment_fixture import BENCH, INCLINE, PULLDOWN

    report, summary, raw = saved_summary(database, identity)
    receipt = {}
    points = {item["id"]: item for item in summary["records"]}
    if not points:
        return receipt
    links = [item for item in report["finding_links"] if item.get("observation_role")]
    category = [link for link in links if link["observation_role"] == "finding"]
    signed = {item["set_uuid"]: item for item in raw}
    stem = output / str(width)

    def open_category(kind):
        signed_prose(page)
        anchor = page.locator(f'[data-hz-brief="{kind}"] a.hz-observation-link')
        anchor.focus()
        assert anchor.evaluate("e=>document.activeElement===e")
        anchor.press("Enter")
        page.locator("[data-hz-selected-set-id]").first.wait_for(state="attached")
        settled(page)
        assert "finding=" + kind in page.url

    def back():
        page.get_by_role("link", name="← 返回月报概览").click()
        page.locator("[data-hz-brief=finding]").wait_for(state="attached")
        settled(page)
        assert page.locator("[data-hz-report-id]").first.get_attribute("data-hz-report-id") == identity

    def choose(name, index):
        combo = page.get_by_role("combobox", name=name, exact=True)
        combo.click()
        page.get_by_role("option").nth(index).click()
        settled(page)

    def verify(location):
        ref = location["record_ref"]
        point, original = points[ref], signed[ref]
        marker = page.locator(f'[data-hz-selected-set-id="{ref}"]')
        expect(marker).to_have_count(1)
        assert location["revision"] == original["revision"] == point["revision"]
        assert str(original["session_id"]) == str(location["session_id"]) == str(point["session_id"])
        label = f"原组修订 {point['revision']} · {ref}"
        expect(page.get_by_text(label, exact=True)).to_be_visible()
        assert point["local_time"] in page.get_by_test_id("stMain").inner_text()
        return {"ref": ref, "revision": point["revision"], "date": point["date"], "time": point["local_time"],
                "exercise": point["display_exercise"], "value": point["value"]}

    first = page.get_by_text("关键记录与实际 RIR", exact=True)
    first.click()
    expect(page.get_by_test_id("stDataFrame")).to_be_visible()
    settled(page)
    page.get_by_test_id("stDataFrame").scroll_into_view_if_needed()
    page.screenshot(path=f"{stem}-records.png")
    first.click()
    settled(page)
    target = summary["targets"][0]
    title = target.get("headline") or (target["label"] + " · 动作变化和对照条件")
    section = page.get_by_test_id("stExpander").get_by_text(title, exact=True).first
    section.click()
    expect(page.get_by_test_id("stPlotlyChart").first).to_be_visible()
    settled(page)
    receipt["charts"] = page.get_by_test_id("stPlotlyChart").count()
    page.get_by_test_id("stPlotlyChart").first.scroll_into_view_if_needed()
    page.screenshot(path=f"{stem}-curve.png")
    section.click()
    settled(page)
    open_category("finding")
    receipt["originals"] = []
    for i, item in enumerate(category):
        if i:
            choose("选择要核对的结论", i)
        for j, location in enumerate(item["observations"]):
            if j:
                choose("核对原组的日期与时刻", j)
            receipt["originals"].append(verify(location))
        if not i:
            page.screenshot(path=f"{stem}-original.png")
    assert {item["ref"] for item in receipt["originals"]} == set(points)
    back()
    # These expectations come from the original fixture inputs, independently
    # of the order of the signed links. The rising exercise is not the action
    # to review in a divergent pair.
    main = {INCLINE} if output.name in {"M04", "M06", "B05"} else {BENCH}
    if output.name == "third_target_counterexample":
        main = {BENCH, PULLDOWN}
    expected_pair = {"M01": (450, 450), "M04": (450, 450), "M06": (405, 450), "B05": (405, 450),
                     "X06": (405, 375), "third_target_counterexample": (68, 70)}.get(output.name)
    if expected_pair:
        open_category("body")
        pairs = ([links[i] for i in summary["brief_links"]["body"]] if "brief_links" in summary else
                 [link for link in links if link["observation_role"] == "body"])
        pair = pairs[0]["observations"]
        verify(pair[0])
        left, right = (points[location["record_ref"]] for location in pair)
        assert left["exercise_id"] == right["exercise_id"] in main
        assert left["value"] > right["value"]
        expected_dates = ("16", "23") if output.name == "B05" else ("21", "25")
        assert (left["date"][-2:], right["date"][-2:]) == expected_dates
        physiology = output.name == "third_target_counterexample"
        metric = "resting_heart_rate_bpm" if physiology else "main_sleep_minutes"
        text = page.get_by_test_id("stMain").inner_text()
        receipt["default_body"] = []
        for location, expected in zip(pair, expected_pair, strict=True):
            assert location["metric"] == metric
            point = points[location["record_ref"]]
            samples = point["physiology" if physiology else "sleep"]
            sample, = [row for row in samples if (row.get("record_refs") or [row.get("record_ref")]) == location["body_refs"]]
            assert sample["value" if physiology else "minutes"] == expected
            assert all(ref in text for ref in location["body_refs"])
            receipt["default_body"].append({**location, "value": expected, "exercise": point["display_exercise"]})
        page.screenshot(path=f"{stem}-body.png")
    if output.name == "M01":
        candidate = next((i, item) for i, item in enumerate(pairs)
                         if [p["date"] for p in item["observations"]] == ["2026-11-05", "2026-11-10"])
        if candidate[0]:
            choose("选择要核对的结论", candidate[0])
        receipt["body"] = []
        for i, location in enumerate(candidate[1]["observations"]):
            if i:
                choose("核对原组的日期与时刻", i)
            detail = verify(location)
            sleep = points[location["record_ref"]]["sleep"][0]
            detail.update(minutes=sleep["minutes"], refs=sleep["record_refs"], revisions=sleep["revisions"])
            assert location["metric"] == "main_sleep_minutes" and location["body_refs"] == detail["refs"]
            text = page.get_by_test_id("stMain").inner_text()
            assert all(ref in text for ref in detail["refs"])
            receipt["body"].append(detail)
        page.get_by_text("主睡眠 405 分钟 · 来源与修订", exact=True).click()
        page.get_by_text("主睡眠 405 分钟 · 来源与修订", exact=True).scroll_into_view_if_needed()
        page.screenshot(path=f"{stem}-counterexample.png")
    if expected_pair:
        back()
    if summary["actions"]:
        open_category("action")
        actions = ([links[i] for i in summary["brief_links"]["action"]] if "brief_links" in summary else
                   [item for item in links if item["observation_role"] == "action"])
        link = actions[0]
        receipt["action"] = verify(link["observations"][0])
        point = points[receipt["action"]["ref"]]
        assert point["exercise_id"] in main, receipt["action"]
        signed_action = next(a for a in summary["actions"] if a["series_id"] == point["series_id"])
        anchor = signed_action.get("latest_actual") or signed_action["baseline"]
        assert (point["id"], point["revision"]) == (anchor["id"], anchor["revision"])
        track = [p for p in points.values() if p["series_id"] == point["series_id"]]
        ordered = sorted(track, key=lambda p: datetime.fromisoformat(p["occurred_at"]), reverse=True)
        assert [item["record_ref"] for item in link["observations"]] == [p["id"] for p in ordered]
        receipt["action"]["latest_signed_record"] = True
        if len(actions) > 1 and ordered[-1]["date"] != ordered[0]["date"]:
            date_range = f"{ordered[-1]['date'][5:]} 至 {ordered[0]['date'][5:]}"
            selector = page.get_by_role("combobox", name="选择要核对的结论", exact=True)
            expect(selector).to_be_visible()
            expect(selector).to_have_value(f"{point['display_exercise']} · 第 {point['set_position']} 组 · {date_range}")
            receipt["action"]["range"] = date_range
        page.screenshot(path=f"{stem}-action.png")
        if output.name in {"F01", "F05"}:
            action = next(a for a in summary["actions"] if a.get("followup") or a.get("new_actuals"))
            prior = action["prior_observation"]
            assert "report=" + prior["source_id"] in page.get_by_role("link", name="查看上一次签发的报告").first.get_attribute("href")
            heading = page.get_by_text(action["exercise"] + " · 此前依据和新记录", exact=True)
            heading.click()
            prior_rows = [("上次签发", prior["baseline"])]
            if output.name == "F05":
                assert action["status"] == "baseline_ineligible" and not action.get("followup")
                prior_rows.append(("本次订正", action["baseline_revision_change"]["current"]))
                new = action["new_actuals"]
            else:
                assert action["status"] == "observed_rise"
                new = action["followup"]["points"]
            assert new
            prior_rows.extend(("新增实绩", point) for point in new)
            receipt["followup"] = []
            panel = heading.locator("xpath=ancestor::details[1]")
            for label, row in prior_rows:
                line = f"{label} · {row['occurred_at'][:16].replace('T', ' ')} · {row['value']:g} 次 · 修订 {row['revision']}"
                expect(panel.get_by_text(line, exact=True)).to_be_visible()
                expect(panel.get_by_text("原组 " + row["id"], exact=True).first).to_be_visible()
                receipt["followup"].append({"text": line, "ref": row["id"]})
            panel.scroll_into_view_if_needed()
            page.screenshot(path=f"{stem}-followup.png")
        back()
    return receipt


def reflow(page, output):
    page.set_viewport_size({"width": 320, "height": 844})
    page.wait_for_timeout(100)
    reflow = {}
    for scale in (100, 150):
        page.add_style_tag(content=f"html {{font-size: {scale}% !important}}")
        measurement = geometry(page)
        assert measurement["overflow"] <= 1
        reflow[str(scale)] = measurement
        page.screenshot(path=output / f"320-{scale}.png")
    assert reflow["150"]["boxes"]["action"]["font_px"] > reflow["100"]["boxes"]["action"]["font_px"]
    return reflow


def exercise(browser, base, output, database, width, month, select_plan, legacy_id=None):
    from monthly_report_v3_browser import connect_page, ledger, settled

    context, page, errors = connect_page(browser, base, width=width)
    page.set_viewport_size({"width": width, "height": 844 if width == 390 else 900})
    view = {"width": width, "errors": errors}
    try:
        if not legacy_id:
            page.goto(base + "/?" + urlencode({"workspace": "review", "report_mode": "month", "report_month": month}))
            generate = page.get_by_role("button", name=f"生成 {month} 月报", exact=True)
            generate.wait_for(timeout=90000)
            settled(page)
            if select_plan:
                page.get_by_role("combobox", name="本次建议参考的计划会话", exact=True).click()
                page.get_by_role("option").last.click()
                settled(page)
            before = ledger(database)
            started = perf_counter()
            if output.name == "failure":
                generate.dblclick()
                view["failure"] = failure_receipt(page, database, output, width, started)
                identity = view["failure"]["id"]
            else:
                generate.click()
                page.locator("[data-hz-report-id]").first.wait_for(state="attached", timeout=90000)
                view["button_seconds"] = perf_counter() - started
                view["generated"] = read(page, database, output, width, generated=True)
                identity = view["generated"]["id"]
                if view["generated"]["version"] in {"observation-reading-3", "observation-reading-4", "observation-reading-5", "observation-reading-6", "observation-reading-7", "observation-reading-8"}:
                    page.reload()
                    expect(page.locator(f'[data-hz-report-id="{identity}"]').first).to_be_attached(timeout=30000)
                    settled(page)
                    view["refresh_generation"] = True
            assert ledger(database)["joint_period_report"] == before["joint_period_report"] + 1
        else:
            identity = legacy_id
        state = ledger(database)
        direct = base + "/?" + urlencode({"workspace": "review", "report": identity})
        started = perf_counter()
        page.goto(direct)
        expect(page.locator(f'[data-hz-report-id="{identity}"]').first).to_be_attached(timeout=90000)
        settled(page)
        view["history_seconds"] = perf_counter() - started
        view["history"] = read(page, database, output, width)
        if "generated" in view:
            assert view["generated"]["download"]["sha256"] == view["history"]["download"]["sha256"]
        if "failure" in view:
            assert all(view["failure"][stage]["sha256"] == view["history"]["download"]["sha256"]
                       for stage in ("pending", "failed"))
        page.reload()
        expect(page.locator(f'[data-hz-report-id="{identity}"]').first).to_be_attached(timeout=90000)
        settled(page)
        if view["history"]["version"] in {"observation-reading-3", "observation-reading-4", "observation-reading-5", "observation-reading-6", "observation-reading-7", "observation-reading-8"}:
            if width == 1440 and output.name == "M01":
                page.locator(".st-key-desktop_navigation").get_by_text("总览", exact=True).click()
                expect(page.locator('[data-hz-render][data-workspace=overview]')).to_have_count(1)
                page.locator(".st-key-desktop_navigation").get_by_text("复盘", exact=True).click()
                expect(page.locator(f'[data-hz-report-id="{identity}"]').first).to_be_attached()
                settled(page)
                view["left_and_returned"] = True
            if output.name in {"M01", "M04", "M06", "M07", "F01", "F05", "same_day_reversal", "B05", "third_target_counterexample", "X06"}:
                view["drill"] = drill(page, identity, database, output, width)
            if width == 390:
                view["reflow"] = reflow(page, output)
        assert ledger(database) == state
        view["read_only_ledger"] = state
        view["model_attempts"] = int(page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls"))
        assert view["model_attempts"] == 0
        assert not errors, errors
        return view
    except Exception:
        page.screenshot(path=output / f"{width}-failed.png")
        (output / f"{width}-failed.txt").write_text(page.get_by_test_id("stMain").inner_text())
        raise
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", choices=(*SCENARIOS, "legacy", "failure"), default=SCENARIOS)
    parser.add_argument("--keep-baseline", type=Path)
    parser.add_argument("--legacy", type=Path)
    args = parser.parse_args()
    root = args.checkout.resolve()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    sys.path[:0] = [str(root / "src"), str(root), str(root / "tools")]
    from monthly_report_v3_browser import browser_launch, copy_database, isolated_app, wrapper

    from healthzip.db.repository import Repository

    for key in list(os.environ):
        if key.startswith(("HEALTHZIP_AI_", "HEALTHZIP_DB")):
            del os.environ[key]
    with sync_playwright() as playwright:
        browser = browser_launch(playwright)
        for case in args.cases:
            output = args.output / case
            output.mkdir(parents=True, exist_ok=False)
            result = {"synthetic_only": True, "case": case, "chromium": browser.version, "views": []}
            for width in (390, 1440):
                with tempfile.TemporaryDirectory() as temp:
                    work = Path(temp)
                    database = work / ".local/healthzip.sqlite3"
                    legacy_id = None
                    if case == "legacy":
                        copy_database(args.legacy, database)
                        with closing(Repository(database)) as repo:
                            legacy_id = repo.one("SELECT report_id FROM joint_period_report WHERE user_id='local'")[0]
                        month, cutoff, select_plan = "2026-11", "2026-12-01T00:00:00+08:00", False
                    else:
                        month, cutoff, select_plan = seed(database, case)
                    script = wrapper(work, cutoff=cutoff)
                    if case == "failure":
                        inject_failure(script)
                    with isolated_app(root, work, script=script) as base:
                        result["views"].append(exercise(browser, base, output, database, width, month,
                                                        select_plan, legacy_id))
                    if args.keep_baseline and case == "M01" and width == 390:
                        copy_database(database, args.keep_baseline)
                print(case, width, "OK", flush=True)
                (output / "receipt.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
        browser.close()


if __name__ == "__main__":
    main()
