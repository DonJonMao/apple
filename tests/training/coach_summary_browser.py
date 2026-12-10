"""Read a synthetic signed J07 archive at the two product viewports."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urljoin, urlsplit

from muscle_judgment_browser import _ledger
from phase4_reaudit_browser import open_report
from playwright.sync_api import expect, sync_playwright
from strength_workbench_browser_check import isolated_app

from healthzip.ai.client import AIConfig
from healthzip.db.repository import Repository
from healthzip.workflows.coach_summary import coach_summary_for_report, summary_markdown
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_muscle_judgment, save_content

ROOT = Path(__file__).resolve().parents[2]
ARCHIVED_MARKDOWN = ROOT / "artifacts/muscle_judgment/revision/real-j07-reissue-r3-month.md"
NEUTRAL_BODY = "现有记录未找到与这次退步相符的身体线索。同期缺少可比的静息心率和 HRV 记录。"
FLEXIBLE_GUIDANCE = "身体状态按当天感受自行调整。"
BODY_LINK = "查看身体记录与配对"
OLD_PREPARATION = ("睡觉和起床时间先照平时。练前核对昨晚睡了多久、醒后精神怎样，"
                   "并在训练页记录「当前总体疲劳」。")
V3_BRIEF_SHA256 = "e89e38a438c1c949be46bf3f675d6e0c9e23bdb4487f16036c09f8041d15d3ca"


def _frozen_brief_fixture(repo, identity, brief, paired, version):
    """Save an older reading with the same immutable underlying evidence."""
    payload = load_report(repo, identity, include_details=True)
    summary = deepcopy(brief)
    summary["version"] = version
    summary.pop("body_details")
    summary["body"] = [deepcopy(paired)]
    action = summary["primary_action"]
    action.pop("body_guidance")
    action.pop("title")
    if version == "coach-summary-1":
        summary.pop("derived_from_legacy")
        part, = summary["parts"]
        part.pop("headline")
        part["scope"] = "杠铃平板卧推退步。"
        summary["body"][0]["statement"] = (
            "4 场匹配 4 个不同夜晚，练前主睡眠均为 7.5 小时。"
            "杠铃平板卧推从 11 次降到 6 次，这些场次的记录削弱了睡眠时长缩短的解释。"
            "同期缺少可比的静息心率和 HRV（SDNN）。"
        )
    else:
        summary["body"][0]["statement"] = (
            "4 场训练对应 4 个不同夜晚，练前主睡眠均为 7.5 小时。杠铃平板卧推从 11 次降到 6 次。"
            "「这几晚越睡越少」这一解释缺少支持。睡眠质量和恢复状态仍待核对。"
            "同期缺少可比的静息心率和 HRV（SDNN）。"
        )
        action.update(body_preparation=OLD_PREPARATION, body_preparation_fact_id=paired["sleep_fact_id"])
        assert hashlib.sha256(summary_markdown(summary, identity).encode()).hexdigest() == V3_BRIEF_SHA256
    old_id = hashlib.sha256(f"synthetic-{version}:{identity}".encode()).hexdigest()
    created_at, markdown = payload["created_at"], payload.pop("markdown")
    payload.update(report_id=old_id, version="joint-period-report-4.14.0", coach_summary=summary)
    manifest = save_content(repo, payload, commit=False)
    manifest.update(report_id=old_id, created_at=created_at)
    repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
                      (old_id, "local", created_at, json.dumps(manifest, ensure_ascii=False), markdown))
    repo.conn.commit()
    replayed = load_report(repo, old_id)
    assert replayed["markdown"] == markdown
    assert coach_summary_for_report(repo, replayed) == summary
    expected = summary_markdown(summary, old_id).encode()
    if version == "coach-summary-1":
        assert expected.startswith("# 12 月力量月报｜记录 4 场训练\n\n## 胸大肌 · 暂难判断\n".encode())
        assert "## 下次先核对杠铃平板卧推".encode() in expected
    return old_id, expected


def _open_markdown_record(context, base, download, identity, action):
    link, = re.findall(r"\[查看首选动作的原组\]\((\?[^)\n]+)\)", download.decode())
    original = action["original"]
    assert parse_qs(urlsplit(link).query) == {
        "workspace": ["review"], "report": [identity], "series": [action["series_id"]],
        "series_day": [original["date"]], "session": [str(original["session_id"])],
        "record": [original["record_id"]],
    }
    with context.new_page() as reader:
        reader.goto(urljoin(base + "/", link))
        expect(reader.locator(f'[data-hz-report-id="{identity}"][data-hz-report-panel="完整轨迹"]')).to_have_count(1)
        expect(reader.locator("[data-hz-report-series-id]")).to_have_attribute("data-hz-report-series-id", action["series_id"])
        marker = reader.locator("[data-hz-report-record-ref]")
        expect(marker).to_have_count(1)
        expect(marker).to_have_attribute("data-hz-report-record-ref", original["record_id"])
        expect(marker).to_have_attribute("data-hz-report-record-session", str(original["session_id"]))
        expect(marker).to_have_attribute("data-hz-report-record-revision", str(original["revision"]))
    return {"record_id": original["record_id"], "revision": original["revision"]}


def _expect_body_pair(page, identity):
    expect(page.locator(f'[data-hz-report-id="{identity}"][data-hz-report-panel="身体"]')).to_have_count(1)
    expect(page.get_by_text("核对睡眠与次数观察的范围")).to_be_visible()
    expect(page.get_by_text("实际配对 4 场", exact=False).first).to_be_visible()
    expect(page.get_by_text("不同完整主睡眠夜 4 夜", exact=False).first).to_be_visible()
    expect(page.get_by_text("对应睡眠：450 min", exact=False).first).to_be_visible()
    expect(page.get_by_text("睡眠原记录：", exact=False).first).to_be_visible()


def _open_markdown_body(context, base, download, identity):
    link, = re.findall(rf"\[{BODY_LINK}\]\((\?[^)\n]+)\)", download.decode())
    assert parse_qs(urlsplit(link).query) == {"workspace": ["review"], "report": [identity], "body": ["1"]}
    with context.new_page() as reader:
        reader.goto(urljoin(base + "/", link))
        _expect_body_pair(reader, identity)


def check_archive(archive, knowledge, out, chromium):
    receipt = json.loads((archive / "receipt.json").read_text())
    assert receipt["synthetic_only"] is True
    identity = receipt["new_month_id"]
    before_bytes = ARCHIVED_MARKDOWN.read_bytes()
    assert before_bytes == (archive / "signed-followup-month.md").read_bytes()
    result = {"synthetic_only": True, "model_calls": 0, "source_report_id": identity, "viewports": {}}
    out.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=out) as temp, patch.dict("os.environ", {
            "HEALTHZIP_AI_API_KEY": "", "HEALTHZIP_AI_BASE_URL": "", "HEALTHZIP_AI_MODEL": "",
            "NO_PROXY": "127.0.0.1,localhost,::1", "no_proxy": "127.0.0.1,localhost,::1"}):
        assert AIConfig.from_env() is None
        folder = Path(temp)
        local = folder / ".local"
        local.mkdir()
        database = local / "healthzip.sqlite3"
        shutil.copy2(archive / "synthetic.sqlite3", database)
        shutil.copytree(knowledge, local / "knowledge")
        with closing(Repository(database)) as repo:
            report = load_report(repo, identity)
            brief = coach_summary_for_report(repo, report)
            assert brief["version"] == "coach-summary-4"
            neutral, = brief["body"]
            assert neutral["statement"] == NEUTRAL_BODY
            paired, = [fact for fact in brief["body_details"] if fact.get("sleep_fact_id")]
            assert paired["night_count"] == 4
            assert "7.5 小时" in paired["statement"] and "这几晚越睡越少" in paired["statement"]
            action = brief["primary_action"]
            signed = read_muscle_judgment(repo, report, action["target_id"])
            assert action["role"] == "signed"
            assert action["exercise_id"] == signed["next_step"]["exercise"]["exercise_id"]
            assert action["kind"] == signed["next_step"]["kind"]
            baseline = signed["personal_refs"][signed["next_step"]["baseline_record_ref"]]
            assert action["original"]["record_id"] == baseline["id"]
            assert action["original"]["revision"] == baseline["revision"]
            assert action["original"]["session_id"] == baseline["session_id"]
            assert action["series_id"] == baseline["series_id"]
            historical = {version: _frozen_brief_fixture(repo, identity, brief, paired, version)
                          for version in ("coach-summary-1", "coach-summary-3")}
        before = _ledger(database)
        expected_md = summary_markdown(brief, identity).encode()
        assert report["markdown"].encode() == before_bytes
        (out / "j07-brief.md").write_bytes(expected_md)
        part, = brief["parts"]
        assert action["body_guidance"] == FLEXIBLE_GUIDANCE
        assert "body_preparation" not in action and "body_preparation_fact_id" not in action
        assert part["scope"] == "目前只对杠铃平板卧推得出退步结论。"
        assert expected_md.count("下次先复测".encode()) == 1
        assert expected_md.count(NEUTRAL_BODY.encode()) == expected_md.count(FLEXIBLE_GUIDANCE.encode()) == 1
        assert expected_md.index(action["condition"].encode()) < expected_md.index(FLEXIBLE_GUIDANCE.encode())
        buried_terms = ("7.5 小时", "不同夜晚", "睡眠质量", "醒后精神", "当前总体疲劳")
        assert all(fragment.encode() not in expected_md for fragment in buried_terms)
        with isolated_app(ROOT, folder) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chromium, headless=True,
                                                  args=["--no-sandbox", "--disable-dev-shm-usage"])
            for width, height in ((390, 844), (1440, 900)):
                with browser.new_context(viewport={"width": width, "height": height}, accept_downloads=True) as context:
                    page = context.new_page()
                    open_report(page, base, {"id": identity})
                    main = page.get_by_test_id("stMain")
                    title = main.get_by_text("胸大肌整体暂难判断是进步、持平还是退步", exact=True)
                    facts = main.get_by_text(part["scope"] + part["facts"], exact=True)
                    expect(title).to_be_visible()
                    expect(facts).to_be_visible()
                    expect(main.get_by_text(NEUTRAL_BODY, exact=True)).to_have_count(1)
                    for fragment in buried_terms:
                        expect(main.get_by_text(fragment, exact=False)).to_have_count(0)
                    expect(main.get_by_text("下次先复测杠铃平板卧推", exact=True)).to_have_count(1)
                    guidance = main.get_by_text(FLEXIBLE_GUIDANCE, exact=True)
                    expect(guidance).to_have_count(1)
                    box = facts.bounding_box()
                    bottom = box["y"] + box["height"]
                    guidance_box = guidance.bounding_box()
                    assert title.bounding_box()["y"] >= 0 and bottom <= height
                    assert guidance_box["y"] + guidance_box["height"] <= height
                    page.screenshot(path=out / f"j07-first-screen-{width}.png")
                    downloads = {}
                    for label, data in (("下载简报 Markdown", expected_md), ("下载这份复盘", before_bytes),
                                        ("下载这份复盘", before_bytes)):
                        with page.expect_download() as received:
                            main.get_by_role("button", name=label, exact=True).click()
                        actual = received.value.path().read_bytes()
                        assert actual == data
                        if label == "下载简报 Markdown":
                            signed_original = _open_markdown_record(context, base, actual, identity, action)
                            _open_markdown_body(context, base, actual, identity)
                        downloads[label] = hashlib.sha256(data).hexdigest()
                    page.get_by_role("button", name=BODY_LINK, exact=True).click()
                    _expect_body_pair(page, identity)
                    result["viewports"][f"{width}x{height}"] = {
                        "facts_bottom_px": round(bottom), "downloads": downloads, "body_pair_reader": True,
                        "explicit_overall_conclusion": True, "neutral_body_and_no_sleep_detail_in_brief": True,
                        "body_guidance_matches_download": True, "markdown_original_link": signed_original,
                        "markdown_body_link": paired["sleep_fact_id"],
                    }
                    if width == 1440:
                        for version, (old_id, expected_old) in historical.items():
                            with context.new_page() as older:
                                open_report(older, base, {"id": old_id})
                                headline = "胸大肌 · 暂难判断" if version == "coach-summary-1" else part["headline"]
                                title = "下次先核对杠铃平板卧推" if version == "coach-summary-1" else "下次先复测杠铃平板卧推"
                                expect(older.get_by_text(headline, exact=True)).to_be_visible()
                                expect(older.get_by_text(title, exact=True)).to_be_visible()
                                expect(older.get_by_text(FLEXIBLE_GUIDANCE, exact=True)).to_have_count(0)
                                if version == "coach-summary-3":
                                    expect(older.get_by_text(OLD_PREPARATION, exact=True)).to_be_visible()
                                for label, data in (("下载简报 Markdown", expected_old), ("下载完整证据 Markdown", before_bytes)):
                                    with older.expect_download() as received:
                                        older.get_by_role("button", name=label, exact=True).click()
                                    assert received.value.path().read_bytes() == data
                            result.setdefault("frozen_replays", {})[version] = {
                                "report_id": old_id, "brief_sha256": hashlib.sha256(expected_old).hexdigest(),
                                "full_bytes_unchanged": True, "retained_historical_text": True,
                            }
            result["chromium"] = browser.version
            browser.close()
        assert _ledger(database) == before
        result["ledger_unchanged"] = True
    (out / "browser-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--knowledge", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium", type=Path)
    args = parser.parse_args()
    check_archive(args.archive, args.knowledge, args.output, args.chromium)
