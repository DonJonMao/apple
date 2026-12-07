"""Exercise both Phase 5 report fixes and genuine earlier frozen reports in Chromium."""
from __future__ import annotations

import argparse
import json
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin

from phase4_audit_browser import choose, lines, main_text, record_card
from phase4_legacy_report_check import receipt
from phase4_reaudit_browser import download, open_report
from phase5_report_fixture import (
    BODY_DAY,
    CORE,
    CUTOFF,
    DUPLICATE_DAY,
    EARLY_CUTOFF,
    EMPTY_DAY,
    MIDNIGHT_DAY,
    MIDNIGHT_END,
    MIXED_DAY,
    REVISED_CUTOFF,
    SINGLE_DAY,
    ZONE,
    import_fixture,
    sample_correction,
)
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report

WIDTHS = (1440, 390)
EMPTY = "该日没有可见的训练记录。"
MISSING = "读数未记录"
DUPLICATE = "有疑似重复的跑步记录，次数待核对"
FROZEN_MISSING = "该版未保存疑似重复运动的明细。"
CATEGORY_STAGE = "睡眠事件、时长与分期"
CATEGORY_STAND = "站立小时"
BODY_LINK = "打开这条原记录的冻结链接"
SEED_NAME = "phase5-seed.json"


def acquire(repo, knowledge, *, day=None, cutoff=CUTOFF, period="day"):
    analysis = {"cutoff_time": cutoff, "timezone": ZONE}
    return create_report(repo, analysis, period=period, report_date=day, knowledge_root=knowledge)


def frozen(repo, report, day):
    return {**receipt(repo, report), "id": report["report_id"], "date": day,
            "period": report["period"], "cutoff": report["cutoff_time"],
            "day_ref": report["calendar_facts"]["days"][day],
            "directory_ref": report.get("trajectory_directory_ref")}


def state(repo):
    return (repo.one("SELECT count(*) FROM joint_period_report")[0],
            repo.one("SELECT count(*) FROM analysis_run")[0],
            repo.one("SELECT count(*) FROM report_content_object")[0])


def fixture(workspace, *, baseline):
    database = workspace / ".local/healthzip.sqlite3"
    knowledge = workspace / ".local/knowledge"
    reports = {}
    source_file = workspace / "phase5-synthetic.zip"
    with closing(Repository(database)) as repo:
        imported = import_fixture(repo, source_file)
        repeat = import_apple_zip(source_file, repo)
        assert repeat.status == "already_imported"
        report_days = {"early": DUPLICATE_DAY, "duplicate": DUPLICATE_DAY, "single": SINGLE_DAY, "empty": EMPTY_DAY,
                       "mixed": MIXED_DAY, "midnight": MIDNIGHT_DAY, "midnight_end": MIDNIGHT_END, "body": BODY_DAY}
        for name, day in report_days.items():
            cutoff = EARLY_CUTOFF if name == "early" else CUTOFF
            report = acquire(repo, knowledge, day=day, cutoff=cutoff)
            reports[name] = frozen(repo, report, day)
            if name == "body":
                original = read_report_day(repo, report, BODY_DAY)
                reports[name]["records"] = {row["source_record_id"]: row for row in original["body"]["records"]}
        for period in ("week", "month"):
            report = acquire(repo, knowledge, period=period, cutoff=f"{DUPLICATE_DAY}T20:00:00+08:00")
            reports[period] = frozen(repo, report, DUPLICATE_DAY)
        workouts = {}
        for row in repo.rows("""
            SELECT w.id, w.source_record_id, w.source_name, w.start_utc, w.end_utc,
                   w.distance_value, w.duration_seconds, r.revision_id, r.available_at
            FROM workout AS w JOIN source_revision AS r ON r.table_name='workout' AND r.record_id=w.id
            ORDER BY w.id
        """):
            workout = dict(row)
            workout["id"] = f"workout:{workout['id']}"
            workouts[workout["source_record_id"]] = workout
        if not baseline:
            prepare_correction(repo, knowledge, reports)
    return {"reports": reports, "workouts": workouts, "inserted": imported.records_inserted, "repeat": repeat.status}


def prepare_correction(repo, knowledge, reports):
    revised_deep = sample_correction(repo, "deep", CORE, CORE, None)
    revised_rhr = sample_correction(repo, "rhr", "62", None, 62)
    updated = acquire(repo, knowledge, day=BODY_DAY, cutoff=REVISED_CUTOFF)
    corrected = read_report_day(repo, updated, BODY_DAY)
    reports["body_latest"] = frozen(repo, updated, BODY_DAY)
    records = reports["body_latest"]["records"] = {row["source_record_id"]: row for row in corrected["body"]["records"]}
    assert records["deep"]["source_revision_id"] == revised_deep
    assert records["rhr"]["source_revision_id"] == revised_rhr
    assert reports["body"]["id"] != updated["report_id"]
    assert reports["body"]["run_id"] != updated["analysis_run_id"]


def grab_download(page, database, data):
    body, sha = download(page, database, data["id"])
    assert sha == data["markdown_sha256"]
    return body, sha


def original_workout(scope, workout, *, include_pending=True):
    identity = workout["source_record_id"]
    expect(scope.get_by_text(f"原始运动记录 {identity}", exact=True)).to_be_visible()
    expect(scope.get_by_text(f"原始运动修订 {workout['revision_id']}", exact=True)).to_be_visible()
    expect(scope.get_by_text(workout["source_name"], exact=False).first).to_be_visible()
    expect(scope.get_by_text(f"开始时间 {DUPLICATE_DAY} 09:00", exact=True)).to_be_visible()
    expect(scope.get_by_text(f"结束时间 {DUPLICATE_DAY} 09:30", exact=True)).to_be_visible()
    reading = r"距离 5,000\.00 m · 时长 1,800\.0 s"
    expect(scope.get_by_text(re.compile(reading))).to_be_visible()
    if include_pending:
        expect(scope.get_by_text("疑似重复 · 次数待核对", exact=True)).to_be_visible()
    rendered = scope.inner_text()
    assert not re.search(r"配速 [0-9]|速度 [0-9]", rendered)
    return rendered


def view_duplicate(page, data, *, is_daily):
    matched = [data["workouts"][identity] for identity in ("duplicate-watch", "duplicate-app")]
    cards = {}
    for workout in matched:
        title = f"核对运动原记录 · {workout['source_name']}"
        expander = page.get_by_test_id("stExpander").filter(has=page.get_by_text(title, exact=True))
        expander.get_by_text(title, exact=True).click()
        cards[workout["source_record_id"]] = original_workout(expander, workout, include_pending=False)
    if is_daily:
        choose(page, "完整轨迹", name="报告阅读")
        page.get_by_role("button", name="跑步 · 原始运动记录", exact=True).click()
        for workout in matched:
            marker = page.locator(f'[data-hz-report-record-ref="{workout["id"]}"]')
            card = record_card(marker)
            expect(card.get_by_role("link", name=BODY_LINK, exact=True)).to_be_visible()
            original_workout(card, workout)
            url = urljoin(page.url, card.get_by_role("link", name=BODY_LINK, exact=True).get_attribute("href"))
            with page.context.new_page() as opened:
                opened.goto(url)
                same = opened.locator(f'[data-hz-report-record-ref="{workout["id"]}"]')
                expect(opened.locator("[data-hz-report-record-ref]")).to_have_count(1)
                frozen_row = record_card(same)
                expect(frozen_row.get_by_text(f"原始运动修订 {workout['revision_id']}", exact=True)).to_be_visible()
        return {"cards": cards, "original_links": len(matched)}
    return {"cards": cards}


def workout_paths(page, base, database, data, mode):
    summary = {}
    baseline = mode == "baseline"
    legacy = mode == "legacy"
    for name in ("duplicate", "early", "single", "empty", "mixed", "midnight", "midnight_end"):
        target = data["reports"][name]
        open_report(page, base, target)
        clean = main_text(page)
        body, sha = grab_download(page, database, target)
        no_training = "当天没有可见训练记录"
        if name == "duplicate":
            if baseline:
                assert EMPTY in clean and no_training in body
                choose(page, "完整轨迹", name="报告阅读")
                expect(page.get_by_text("这份报告没有可展开的冻结轨迹。", exact=True)).to_be_visible()
                extra = {"trajectory_total": 0}
            elif legacy:
                assert FROZEN_MISSING in clean and no_training in body
                extra = {"limitation": FROZEN_MISSING}
            else:
                for text in (clean, body):
                    assert DUPLICATE in text and "原始条目 2 条" in text, text
                    assert "运动记录 2 次" not in text and "10 公里" not in text and "60 分钟" not in text
                    assert no_training not in text and "当天未找到可用训练记录" not in text and EMPTY not in text
                extra = view_duplicate(page, data, is_daily=True)
        elif name in {"early", "single", "midnight"}:
            assert "运动记录 1 次" in clean and "运动记录 1 次" in body
            assert "跑步 · 30 分钟 · 5 公里" in clean and "跑步 · 30 分钟 · 5 公里" in body
            assert DUPLICATE not in clean and DUPLICATE not in body
            if name == "early":
                choose(page, "完整轨迹", name="报告阅读")
                page.get_by_role("button", name="跑步 · 原始运动记录", exact=True).click()
                watch = data["workouts"]["duplicate-watch"]
                marker = page.locator(f'[data-hz-report-record-ref="{watch["id"]}"]')
                expect(page.locator("[data-hz-report-record-ref]")).to_have_count(1)
                expect(marker).to_have_attribute("data-hz-report-record-revision", str(watch["revision_id"]))
                page.reload()
                open_report(page, base, target)
                assert "运动记录 1 次" in main_text(page)
            extra = {}
        elif name in {"empty", "midnight_end"}:
            if not legacy:
                assert EMPTY in clean
            assert no_training in body
            extra = {}
        else:
            assert "运动记录 1 次" in clean and "运动记录 1 次" in body
            assert "跑步 · 20 分钟 · 3 公里" in clean and "跑步 · 20 分钟 · 3 公里" in body
            if mode == "revised":
                assert DUPLICATE in clean and DUPLICATE in body and "原始条目 2 条" in body
            extra = {}
        summary[name] = {"id": target["id"], "cutoff": target["cutoff"], "date": target["date"],
            "view": lines(clean, r"疑似重复|运动记录.*次|原始条目|没有可见|未保存|跑步.*分钟"),
            "markdown": lines(body, r"疑似重复|运动记录.*次|原始条目|没有可见|跑步.*分钟"),
            "markdown_sha256": sha, **extra}
    return summary


def period_day(page, base, data, mode):
    periods = {}
    for kind in ("week", "month"):
        target = data["reports"][kind]
        open_report(page, base, target)
        page.get_by_role("button", name="打开报告内的训练日", exact=True).click()
        expect(page.get_by_role("heading", name=f"{DUPLICATE_DAY} · 训练日", exact=True)).to_be_visible()
        text = main_text(page)
        if mode == "baseline":
            assert EMPTY in text
            details = {}
        elif mode == "legacy":
            assert FROZEN_MISSING in text
            details = {}
        else:
            assert DUPLICATE in text and EMPTY not in text and "运动记录 2 次" not in text
            details = view_duplicate(page, data, is_daily=False)
        periods[kind] = {"id": target["id"], "date": DUPLICATE_DAY,
            "scope": lines(text, r"疑似重复|运动记录.*次|没有可见|未保存"), **details}
    return periods


def body_cards(page, database, target, *, baseline, corrected=False):
    overview = main_text(page)
    body, sha = grab_download(page, database, target)
    expected = {"deep": "核心睡眠" if corrected else "深睡", "stood": "站立达标",
                "unknown": "类别尚未映射", "missing": MISSING, "zero": r"(?<!\d)0(?:\.0)? kcal",
                "rhr": r"62(?:\.0)? bpm" if corrected else r"58(?:\.0)? bpm"}
    if baseline:
        expected.update(deep=MISSING, stood=MISSING, unknown=MISSING)
    for reading in expected.values():
        assert re.search(reading, overview), (reading, overview)
    tracks = {"deep": CATEGORY_STAGE, "stood": CATEGORY_STAND, "unknown": CATEGORY_STAND,
              "missing": CATEGORY_STAND, "zero": "活动能量", "rhr": "日静息心率"}
    choose(page, "完整轨迹", name="报告阅读")
    actual = {}
    for identity, reading in expected.items():
        button = page.get_by_role("button", name=re.compile(f"^{tracks[identity]}"))
        button.click()
        observation = target["records"][identity]
        marker = page.locator(f'[data-hz-report-record-ref="{observation["id"]}"]')
        card = record_card(marker)
        expect(card.get_by_text(re.compile(reading))).to_be_visible()
        expect(marker).to_have_attribute("data-hz-report-record-revision", str(observation["source_revision_id"]))
        link = card.get_by_role("link", name=BODY_LINK, exact=True)
        expect(link).to_be_visible()
        raw = observation["category_value"]
        if not baseline and raw:
            expect(card.get_by_text(f"原始类别 {raw}", exact=True)).to_be_visible()
            expect(card.get_by_text(re.compile(f"{BODY_DAY}.*")).first).to_be_visible()
            href = urljoin(page.url, link.get_attribute("href"))
            with page.context.new_page() as opened:
                opened.goto(href)
                for _ in range(2):
                    expect(opened.locator("[data-hz-report-record-ref]")).to_have_count(1)
                    row = opened.locator(f'[data-hz-report-record-ref="{observation["id"]}"]')
                    shown = record_card(row)
                    expect(shown.get_by_text(re.compile(reading))).to_be_visible()
                    expect(shown.get_by_text(f"原始类别 {raw}", exact=True)).to_be_visible()
                    opened.reload()
        if identity in {"deep", "stood", "unknown", "missing"}:
            expect(page.get_by_test_id("stPlotlyChart")).to_have_count(0)
        actual[identity] = {"ref": observation["id"], "revision": observation["source_revision_id"],
                            "raw_value": observation["raw_value"], "category_value": raw, "view": card.inner_text()}
        page.get_by_role("button", name="返回轨迹列表", exact=True).click()
        expect(page.locator("[data-hz-report-series-id]")).to_have_count(0)
    return {"id": target["id"], "run_id": target["run_id"], "cutoff": target["cutoff"],
            "overview": lines(overview, r"深睡|核心|站立|未记录|合成分类|bpm|kcal"),
            "markdown_sha256": sha, "markdown": lines(body, r"身体|睡眠|站立"), "cards": actual}


def execute(root, workspace, output, mode, data):
    database = workspace / ".local/healthzip.sqlite3"
    reports = data["reports"]
    with closing(Repository(database)) as repo:
        for target in reports.values():
            original = load_report(repo, target["id"])
            expected = frozen(repo, original, target["date"])
            assert all(target[key] == value for key, value in expected.items())
        before = state(repo)
    with isolated_app(root, workspace) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        results = {}
        for width in WIDTHS:
            with browser.new_context(viewport={"width": width, "height": 844}) as context:
                context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
                page = context.new_page()
                try:
                    workouts = workout_paths(page, base, database, data, mode)
                    periods = period_day(page, base, data, mode)
                    body_report = reports["body"]
                    open_report(page, base, body_report)
                    body = body_cards(page, database, body_report, baseline=mode == "baseline")
                    revised = {}
                    if mode == "revised":
                        latest = reports["body_latest"]
                        open_report(page, base, latest)
                        revised = {"new_body": body_cards(page, database, latest, baseline=False, corrected=True)}
                        open_report(page, base, body_report)
                        reopened = main_text(page)
                        assert "深睡" in reopened and "58.0 bpm" in reopened and "62.0 bpm" not in reopened
                        _, sha = grab_download(page, database, body_report)
                        assert sha == body["markdown_sha256"]
                    results[str(width)] = {"workouts": workouts, "period_days": periods, "body": body, **revised}
                except Exception:
                    (output / f"failure-{width}.txt").write_text(page.locator("body").inner_text(), encoding="utf-8")
                    page.screenshot(path=output / f"failure-{width}.png")
                    raise
        with closing(Repository(database)) as repo:
            assert state(repo) == before
        reanalysis = {}
        if mode == "legacy":
            old = reports["duplicate"]
            with closing(Repository(database)) as repo:
                new = acquire(repo, workspace / ".local/knowledge", day=DUPLICATE_DAY, cutoff=REVISED_CUTOFF)
                target = frozen(repo, new, DUPLICATE_DAY)
                assert target["id"] != old["id"] and target["run_id"] != old["run_id"]
                assert frozen(repo, load_report(repo, old["id"]), DUPLICATE_DAY) == old
                after = state(repo)
                assert after[:2] == (before[0] + 1, before[1] + 1)
            for width in WIDTHS:
                with browser.new_context(viewport={"width": width, "height": 844}) as context:
                    page = context.new_page()
                    open_report(page, base, target)
                    expect(page.get_by_text(DUPLICATE, exact=False).first).to_be_visible()
                    text, sha = grab_download(page, database, target)
                    assert DUPLICATE in text and "当天没有可见训练记录" not in text
                    reanalysis[str(width)] = {"new": target, "download_sha256": sha, "old": old}
            with closing(Repository(database)) as repo:
                assert state(repo) == after
        version = browser.version
        browser.close()
    return {"entrypoint": "app.py", "browser": version, "mode": mode, "synthetic_only": True,
            "imported": data["inserted"], "repeat_import": data["repeat"], "raw_workouts": data["workouts"],
            "frozen_reports": {key: {field: value for field, value in report.items() if field != "records"}
                               for key, report in reports.items()},
            "explicit_reanalysis": reanalysis,
            "read_created_reports": 0, "read_created_runs": 0, "read_created_objects": 0, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--mode", choices=("baseline", "revised", "legacy"), default="revised")
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    def run(workspace):
        seed = workspace / SEED_NAME
        if args.mode == "legacy":
            data = json.loads(seed.read_text(encoding="utf-8"))
        else:
            work_db = workspace / ".local/healthzip.sqlite3"
            if work_db.exists():
                raise ValueError("Supply a fresh synthetic workspace")
            data = fixture(workspace, baseline=args.mode == "baseline")
            seed.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result = execute(args.app_root.resolve(), workspace, output, args.mode, data)
        (output / "browser-results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")

    if args.workspace:
        workspace = args.workspace.resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        run(workspace)
    else:
        if args.mode == "legacy":
            raise ValueError("Pass --workspace for the saved baseline fixture")
        with TemporaryDirectory(prefix="synthetic-phase5-reports-") as folder:
            run(Path(folder))


if __name__ == "__main__":
    main()
