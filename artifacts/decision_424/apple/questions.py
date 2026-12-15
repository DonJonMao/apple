"""Synthetic question-page holdouts, separate database per case, Playwright controls."""

import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from xml.etree.ElementTree import SubElement, fromstring, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from playwright.sync_api import sync_playwright

from healthzip.analytics.body_questions import QUESTIONS
from healthzip.training.service import TrainingService
from tests.muscle_judgment_fixture import BENCH, CHEST, EQUIPMENT, _session, training_clock

output = Path(sys.argv[1]).resolve()
case = sys.argv[2]
out = output / case
out.mkdir(parents=True)
sys.path[:0] = [str(output.parent), str(output.parent / "Cdriver")]
import calendar_app  # noqa: E402
from replay import Repository, archive, import_apple_zip  # noqa: E402

calendar_app.SUNDAY = datetime.fromisoformat("2026-12-14T17:00:00+08:00")
db = out / ".local/healthzip.sqlite3"
repo = Repository(db)
names = {
    "known": ("SleepAnalysis", "HeartRateVariabilitySDNN"),
    "weight": ("BodyMass",),
    "sleep": ("SleepAnalysis",),
    "sdnn": ("HeartRateVariabilitySDNN",),
    "combined": ("BodyMass", "SleepAnalysis", "HeartRateVariabilitySDNN"),
}
if case in names:
    with ZipFile(archive(out, "source.zip")) as z:
        doc = fromstring(z.read("apple_health_export/导出.xml"))
    for time, value in (("06:15", 99), ("08:30", 46)):
        instant = "2026-12-13 " + time + ":00 +0800"
        SubElement(
            doc,
            "Record",
            type="HKQuantityTypeIdentifierHeartRateVariabilitySDNN",
            sourceName="腕表",
            device="腕表 01",
            sourceVersion="1",
            value=str(value),
            unit="ms",
            startDate=instant,
            endDate=instant,
            creationDate=instant,
        )
    for row in list(doc):
        if row.tag != "ExportDate" and not any(
            row.get("type", "").endswith(tag) for tag in names[case]
        ):
            doc.remove(row)
    with ZipFile(out / "input.zip", "w", ZIP_DEFLATED) as z:
        z.writestr("apple_health_export/导出.xml", tostring(doc, encoding="utf-8"))
    result = import_apple_zip(out / "input.zip", repo)
    assert result.status == "completed" and not result.errors_count
    # A controlled late upload on the 14th, after the selected two-day window.
    repo.conn.execute("UPDATE source_revision SET available_at='2026-12-14T02:00:00Z'")
    if case == "known":
        # Synthetic control only. Assign a declared measurement protocol to both observation forms.
        for row in repo.conn.execute("SELECT id,metadata_json FROM health_sample").fetchall():
            protocol = {
                **json.loads(row[1]),
                "protocol_id": "synthetic-window-1",
                "posture": "seated",
                "sampling_mode": "active",
            }
            payload = json.dumps(protocol, ensure_ascii=False)
            repo.conn.execute(
                "UPDATE health_sample SET metadata_json=? WHERE id=?", (payload, row[0])
            )
            repo.conn.execute(
                "UPDATE source_revision SET payload_json=json_set(payload_json,'$.metadata_json',?) WHERE table_name='health_sample' AND record_id=?",
                (payload, row[0]),
            )
    repo.conn.commit()
if case in ("strength", "combined"):
    identity, kind, *_ = EQUIPMENT[BENCH]
    with training_clock("2026-12-01T00:00:00+08:00"):
        TrainingService(repo).create_equipment(identity, kind, equipment_id=identity)
    for day, reps in [("2026-12-12", 9), ("2026-12-13", 11)]:
        _session(repo, day, {BENCH: reps}, order=[BENCH], target=CHEST)
repo.close()


def rows():
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as c:
        return dict(
            samples=c.execute(
                "SELECT canonical_type,normalized_value,raw_unit,source_name,local_datetime,record_status FROM health_sample ORDER BY id"
            ).fetchall(),
            sets=c.execute(
                "SELECT set_uuid,revision,reps,rir,load_value,load_unit,ended_at FROM strength_set ORDER BY id"
            ).fetchall(),
            counts={
                table: c.execute("SELECT count(*) FROM " + table).fetchone()[0]
                for table in (
                    "strength_session",
                    "training_event",
                    "joint_period_report",
                    "source_revision",
                )
            },
        )


data = dict(case=case, before=rows(), steps=[], errors=[], blocked=[])


def save():
    (out / "receipt.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))


save()


def settle():
    p.wait_for_timeout(390)
    p.get_by_test_id("stStatusWidget").wait_for(state="hidden", timeout=24000)
    p.wait_for_timeout(240)
    assert p.get_by_test_id("stException").count() == 0


def radio(s):
    p.get_by_role("radio", name=s, exact=True).locator("xpath=ancestor::label[1]").first.click()
    settle()


def pick(q):
    p.get_by_role("combobox", name="想了解的问题", exact=True).click()
    p.get_by_role("option", name=QUESTIONS[q][0], exact=True).click()
    title = {"W4": "长期变化与训练目标", "W5": "体重与绝对表现", "W6": "睡眠与 SDNN"}[q]
    p.get_by_role("heading", name=title, exact=True).first.wait_for(state="visible", timeout=20000)
    settle()


def source(s):
    p.get_by_role("button", name="记录来源", exact=True).first.click()
    pop = p.get_by_test_id("stPopoverBody")
    pop.get_by_role("combobox", name="记录来源").click()
    p.get_by_role("option", name=s, exact=True).click()
    settle()
    p.keyboard.press("Escape")
    settle()


def snap(label, top=True):
    if top:
        p.get_by_test_id("stMain").evaluate("e=>e.scrollTop=0")
    p.wait_for_timeout(220)
    text = p.locator("body").inner_text()
    (out / (label + ".txt")).write_text(text)
    p.screenshot(path=out / (label + ".png"))
    data["steps"].append(
        dict(
            label=label,
            width=p.get_by_test_id("stMain").evaluate(
                "e=>[e.clientWidth,e.scrollWidth,e.scrollTop]"
            ),
        )
    )
    save()
    print(label, text.replace("\n", " ")[-480:], flush=True)


def custom():
    radio("自定义")
    if not p.get_by_text("使用上述日期范围", exact=True).first.is_visible():
        p.locator("summary").filter(has_text="自定义范围").first.click()
        settle()
    field = p.get_by_test_id("stDateInput").first
    for group, segment, digits in [
        ("start", "day", "12"),
        ("start", "month", "12"),
        ("end", "day", "13"),
    ]:
        field.locator(f'[data-range-field="{group}"] [data-type="{segment}"]').click()
        p.keyboard.type(digits, delay=75)
        p.wait_for_timeout(170)
    p.keyboard.press("Tab")
    settle()
    if not p.get_by_role("checkbox", name="使用上述日期范围").first.is_checked():
        p.get_by_text("使用上述日期范围", exact=True).first.click()
        settle()
    p.locator("summary").filter(has_text="自定义范围").first.click()
    settle()


def replay():
    p.locator("summary").filter(has_text="自定义范围").first.click()
    settle()
    p.get_by_text("按当时已知资料回放", exact=True).first.click()
    settle()
    p.locator("summary").filter(has_text="自定义范围").first.click()
    settle()


with calendar_app.isolated_app(Path.cwd(), out) as base, sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.environ["CHROME"], args=["--no-sandbox", "--disable-dev-shm-usage"]
    )
    p = browser.new_page(
        viewport={"width": 390, "height": 844},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        color_scheme="light",
    )
    p.route(
        "http**/*",
        lambda r: (
            r.continue_()
            if r.request.url.startswith(base + "/")
            else (data["blocked"].append(r.request.resource_type), r.abort())
        ),
    )
    p.on("pageerror", lambda e: data["errors"].append(str(e)))
    p.clock.install(time=calendar_app.SUNDAY)
    p.set_default_timeout(9000)
    data["browser"] = browser.version
    try:
        p.goto(base + "/")
        p.locator("footer.app-footer").wait_for(timeout=34000)
        settle()
        p.get_by_role("button", name="菜单 · ").first.click()
        p.get_by_test_id("stPopoverBody").get_by_role(
            "button", name="复盘", exact=True
        ).first.click()
        settle()
        radio("问题分析")
        radio("本月")
        for q in ["W4", "W5", "W6"]:
            pick(q)
            snap(q + "-month")
            if case == "strength" and q == "W4":
                p.locator("summary").filter(has_text="普通训练的完整轨迹").first.click()
                settle()
                snap(q + "-sets", False)
            if case == "known" and q == "W6":
                for title, label in [
                    ("本组配对日期与适用性", "pair"),
                    ("未能配对的记录", "unpaired"),
                ]:
                    summary = p.locator("summary").filter(has_text=title).first
                    summary.wait_for(state="visible", timeout=18000)
                    if summary.count():
                        summary.click()
                        settle()
                        summary.evaluate("e=>e.scrollIntoView({block:'start'})")
                        snap(q + "-" + label, False)
            if q == "W6" and case in ["sleep", "sdnn", "combined", "known"]:
                detail = p.locator("summary").filter(has_text="本次观察与生活记录")
                if detail.count():
                    detail.first.click()
                    settle()
                    snap(q + "-evidence", False)
        if case == "combined":
            custom()
            for q in ["W4", "W5", "W6"]:
                pick(q)
                snap(q + "-custom")
                for name in ["腕表", "手机"] if q == "W6" else ["家用秤", "旅行秤"]:
                    source(name)
                    snap(q + "-" + name)
                source("全部来源（分别展示）")
                replay()
                snap(q + "-replay")
                replay()
                snap(q + "-again")
        data["after"] = rows()
        save()
        assert data["before"] == data["after"]
        assert not data["errors"] and not data["blocked"]
    except Exception:
        snap("driver-stop", False)
        raise
    finally:
        browser.close()

if case == "known":
    from healthzip.analytics.body_metrics import analyze_questions

    repo = Repository(db)
    q = analyze_questions(
        repo,
        question_ids=["W6"],
        window_start="2026-12-12T00:00:00+08:00",
        window_end="2026-12-14T00:00:00+08:00",
        cutoff_time=calendar_app.SUNDAY.isoformat(),
    )[0]
    repo.close()
    detail = q["association"]
    (out / "paired.json").write_text(json.dumps(detail, ensure_ascii=False, indent=2, default=str))
    (group,) = detail["groups"]
    (pair,) = group["pairs"]
    assert pair["value"] == 46 and pair["sleep_hours"] == 7.5
    assert len(detail["unmatched"]) == 1 and len(detail["raw_sdnn_observations"]) == 2
    assert group["status"] == "descriptive_only"
