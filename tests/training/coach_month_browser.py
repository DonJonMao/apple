"""Generate and read the monthly overview through the production report paths."""
from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import ExitStack, closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urljoin, urlsplit

from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.training.service import TrainingService
from healthzip.workflows.coach_summary import summary_markdown
from healthzip.workflows.muscle_judgment import JudgmentRequest
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    ZONE,
    _session,
    seed_judgment_user,
    training_clock,
)
from tests.muscle_judgment_knowledge_fixture import ENDPOINT, seed_muscle_judgment_knowledge
from tests.muscle_judgment_selection_fixture import controlled_selection_response

ROOT = Path(__file__).resolve().parents[2]
DAYS = ("2026-12-02", "2026-12-04", "2026-12-07", "2026-12-09")
FINAL_DROP_DAYS = ("2026-12-01", "2026-12-02", "2026-12-04", "2026-12-06", "2026-12-07", "2026-12-09")
CUTOFF = "2026-12-10T23:50:00+08:00"
EXERCISES = (BENCH, INCLINE, FLY)
CORE = {BENCH: (11, 8, 7, 6), INCLINE: (10, 8, 7, 6), FLY: (12, 12, 12, 12)}
FINAL_DROP = {BENCH: (13, 13, 13, 13, 13, 12)}


class _ReportClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat(CUTOFF).astimezone(tz)


def seed_report_inputs(folder, scenario):
    local = folder / ".local"
    local.mkdir(parents=True)
    knowledge = local / "knowledge"
    with ExitStack() as clock:
        for module in ("healthzip.knowledge.store", "healthzip.knowledge.core", "healthzip.knowledge.muscle_judgment",
                       "tests.muscle_judgment_knowledge_fixture"):
            clock.enter_context(patch(module + ".now", return_value="2026-10-01T00:00:00+00:00"))
        seed_muscle_judgment_knowledge(knowledge)
    with closing(Repository(local / "healthzip.sqlite3")) as repo:
        seed_judgment_user(repo)
        sequences = FINAL_DROP if scenario == "last-only" else CORE
        days = FINAL_DROP_DAYS if scenario == "last-only" else DAYS
        for index, day in enumerate(days):
            by_exercise = {exercise: values[index] for exercise, values in sequences.items()}
            records = _session(repo, day, by_exercise, order=tuple(sequences), target=CHEST,
                               sleep_minutes=450 if scenario == "core" else None)
            if scenario == "missing":
                service = TrainingService(repo)
                with training_clock(day + "T18:30:00+08:00"):
                    for exercise, row in records.items():
                        service.edit_set(row["set_uuid"], {"rir": None}, base_revision=row["revision"],
                                         event_id=f"month-missing-effort-{day}-{exercise}")


def month_report(folder, stage, scenario):
    local = folder / ".local"
    calls = []

    def choose(_, __, request, ___):
        calls.append("controlled")
        case = json.loads(request["messages"][1]["content"])["case"]
        bench = next(ref for ref, name in case["exercises"].items() if name == "杠铃平板卧推")
        return controlled_selection_response(request, direction="declining", action=bench)

    consent = NetworkConsent(True)
    runtime = JudgmentRequest(
        MuscleJudgmentClient(AIConfig(ENDPOINT, "controlled", "synthetic", muscle_judgment_selection=True),
                             transport=choose), consent.grant())
    with patch("healthzip.knowledge.KnowledgeWorkbench", lambda root, **kwargs: KnowledgeWorkbench(
            root, environment_kind="synthetic_test", **kwargs)), patch("healthzip.workflows.period_report.datetime", _ReportClock):
        with closing(Repository(local / "healthzip.sqlite3")) as repo:
            report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE}, period="month",
                                   display_count=2, knowledge_root=local / "knowledge", judgment_request=(
                                       runtime if scenario == "core" else None),
                                   request_id=f"coach-month-{scenario}-{stage}")
            reopened = load_report(repo, report["report_id"])
            assert reopened["coach_summary"] == report["coach_summary"]
            assert reopened["markdown"] == report["markdown"]
            entry = read_muscle_judgment(repo, report, CHEST)
            if stage == "before" or scenario != "core":
                assert len(calls) == (1 if scenario == "core" else 0)
            if scenario == "core":
                assert entry["status"] == "completed" and entry["judgment_scope"] == "single_action", entry
                assert entry["next_step"]["exercise"]["exercise_id"] == BENCH
            multi = read_multi_period(repo, report, fields=("strength", "periods"))
    tracks = {}
    for item in multi["strength"]:
        exercise = item.get("exercise_id")
        if exercise not in EXERCISES:
            continue
        originals = [point for point in item["points"] if point["date"][:7] == "2026-12"]
        if not originals:
            continue
        assert exercise not in tracks
        tracks[exercise] = {
            "series_id": item["series_id"], "position": item.get("position"), "load": item.get("load"),
            "load_basis": item.get("load_basis"), "originals": [
                {key: point[key] for key in ("date", "session_id", "record_id", "revision", "value", "recorded_unit")}
                for point in originals],
        }
    expected = FINAL_DROP if scenario == "last-only" else CORE
    assert tracks.keys() == expected.keys()
    for exercise, values in expected.items():
        originals = tracks[exercise]["originals"]
        assert [point["date"] for point in originals] == list(FINAL_DROP_DAYS if scenario == "last-only" else DAYS)
        assert tuple(point["value"] for point in originals) == values
        assert len({row["session_id"] for row in originals}) == len(values)
        assert all(row["record_id"] and row["revision"] for row in originals)
    return report, entry, tracks, len(calls)


def write_report(folder, output, stage, scenario, *, seed=False):
    if seed:
        seed_report_inputs(folder, scenario)
    report, entry, tracks, calls = month_report(folder, stage, scenario)
    summary = report["coach_summary"]
    if stage == "before":
        assert summary["version"] == "coach-summary-4"
    else:
        assert summary["version"] in {"coach-summary-5", "coach-summary-6", "coach-summary-7"}
        part, = summary["parts"]
        if scenario == "last-only":
            assert part["main_finding"]["pattern"] == "last_drop"
            assert "末次" in part["main_finding"]["headline"]
        if scenario == "missing":
            assert summary["body_state"]["status"] == "missing"
            assert all({"rir", "rest_seconds"} <= set(row["conditions"]["unknown"])
                       for row in summary["track_facts"].values())
    full = report["markdown"].encode()
    brief = summary_markdown(summary, report["report_id"]).encode()
    output.mkdir(parents=True, exist_ok=True)
    name = f"{scenario}-{stage}"
    (output / f"{name}-full.md").write_bytes(full)
    (output / f"{name}-brief.md").write_bytes(brief)
    details = {
        "synthetic": True, "id": report["report_id"], "report_version": report["version"],
        "summary_version": summary["version"], "cutoff": CUTOFF, "timezone": str(ZONE),
        "files": {"brief_sha256": hashlib.sha256(brief).hexdigest(), "full_sha256": hashlib.sha256(full).hexdigest()},
        "judgment_scope": entry.get("judgment_scope"), "controlled_model_calls": calls, "tracks": tracks,
    }
    (output / f"{name}-receipt.json").write_text(json.dumps(details, ensure_ascii=False, indent=2) + "\n")
    return report, tracks


def revise_inputs(folder, report, tracks):
    """Append fresh actuals and revise an original, then issue a new report."""
    local = folder / ".local"
    day = "2026-12-11"
    original = tracks[BENCH]["originals"][-1]
    with closing(Repository(local / "healthzip.sqlite3")) as repo:
        with training_clock(f"{day}T11:00:00+08:00"):
            updated = TrainingService(repo).edit_set(original["record_id"], {"reps": 9},
                base_revision=original["revision"], event_id="coach-month-updated-original")
        _session(repo, day, {BENCH: 10}, order=(BENCH,), target=CHEST)
        next_report = create_report(repo, {"cutoff_time": f"{day}T23:50:00+08:00", "timezone": ZONE},
                                    period="month", display_count=2, knowledge_root=local / "knowledge",
                                    request_id="coach-month-with-new-records")
        old = load_report(repo, report["report_id"])
        assert old["coach_summary"] == report["coach_summary"] and old["markdown"] == report["markdown"]
        assert next_report["report_id"] != old["report_id"]
        assert next_report["coach_summary"]["sessions"] == 5
        multi = read_multi_period(repo, next_report, fields=("strength",))
        points = [point for row in multi["strength"] if row.get("exercise_id") == BENCH for point in row["points"]]
        revised, = [point for point in points if point["record_id"] == original["record_id"]]
        assert (revised["revision"], revised["value"]) == (updated["revision"], 9)
        assert any(point["date"] == day and point["value"] == 10 for point in points)
        update = next_report["coach_summary"]["observation_update"]
        assert update["report_id"] == report["report_id"] and update["status"] == "conditions_changed"
        assert {action["exercise_id"]: action["state"] for action in update["actions"]} == {
            BENCH: "conditions_changed", INCLINE: "pending"}
    return {"new_report_id": next_report["report_id"], "new_session_date": day, "revised_original": original["record_id"],
            "archived_revision": original["revision"], "current_revision": updated["revision"],
            "observation_update": {"status": update["status"], "overview": update["statement"],
                                   "actions": [action["statement"] for action in update["actions"]]}}


def _download(page, label, expected):
    with page.expect_download() as received:
        page.get_by_role("button", name=label, exact=True).click()
    downloaded = received.value.path().read_bytes()
    assert downloaded == expected
    return hashlib.sha256(downloaded).hexdigest()


def _open_original(context, base, url, identity, series, point):
    from playwright.sync_api import expect

    assert parse_qs(urlsplit(url).query) == {
        "workspace": ["review"], "report": [identity], "series": [series],
        "series_day": [point["date"]], "session": [str(point["session_id"])], "record": [point["record_id"]],
    }
    with context.new_page() as page:
        page.goto(urljoin(base + "/", url))
        expect(page.locator(f'[data-hz-report-id="{identity}"][data-hz-report-panel="完整轨迹"]')).to_have_count(1)
        expect(page.locator("[data-hz-report-series-id]")).to_have_attribute("data-hz-report-series-id", series)
        anchor = page.locator("[data-hz-report-record-ref]")
        expect(anchor).to_have_attribute("data-hz-report-record-ref", point["record_id"])
        expect(anchor).to_have_attribute("data-hz-report-record-session", str(point["session_id"]))
        expect(anchor).to_have_attribute("data-hz-report-record-revision", str(point["revision"]))


def _check_cutoff_and_finding(page, report):
    from playwright.sync_api import expect

    from healthzip.workflows.coach_summary import part_interpretation, part_tracks, summary_title

    summary = report["coach_summary"]
    part, = summary["parts"]
    finding = part["main_finding"]
    header = summary_title(summary)
    assert "12 月 10 日" in header and "4 场" in header
    assert finding["headline"].endswith("完成次数连续下降。")
    assert all(name in finding["headline"] for name in ("杠铃平板卧推", "上斜哑铃卧推"))
    assert part["direction"] == "暂难判断"
    main = page.get_by_test_id("stMain")
    expect(main.get_by_text(header, exact=True)).to_be_visible()
    headline = main.get_by_text(finding["headline"], exact=True)
    expect(headline).to_be_in_viewport(ratio=1)
    expect(main.get_by_text(part_interpretation(part), exact=True)).to_be_visible()
    expect(main.get_by_text("根据已冻结报告整理。", exact=True)).to_have_count(0)
    key_rows, _ = part_tracks(summary, part)
    assert {track["exercise_id"] for track in key_rows} == set(EXERCISES)
    for track in key_rows:
        expect(main.get_by_text(track["label"], exact=True)).to_be_visible()
        if summary["version"] in {"coach-summary-6", "coach-summary-7"}:
            expect(main.get_by_text(track["overview"], exact=False)).to_be_visible()
        else:
            expect(main.get_by_text(track["observation"], exact=False)).to_be_visible()
            expect(main.get_by_text(track["dates_label"], exact=True).first).to_be_visible()
        assert [point["date"] for point in track["points"]] == list(DAYS)
    dimensions = main.evaluate("(node) => [node.clientWidth, node.scrollWidth]")
    assert dimensions[1] <= dimensions[0] + 1, dimensions
    box = headline.bounding_box()
    return {"headline_bottom_px": round(box["y"] + box["height"]), "no_horizontal_overflow": True}


def _check_observation_and_details(context, page, base, report, tracks):
    from playwright.sync_api import expect

    from healthzip.workflows.coach_summary import body_sections, next_observation_lines

    identity = report["report_id"]
    summary = report["coach_summary"]
    brief = summary_markdown(summary, identity)
    title, lines = next_observation_lines(summary)
    assert any("卧推" in line and "上斜" in line for line in lines)
    body = [reading["statement"] for _, readings in body_sections(summary) for reading in readings]
    for text in [title, *lines, *body]:
        expect(page.get_by_text(text, exact=True)).to_be_visible()
        assert text in brief
    brief_hash = _download(page, "下载简报 Markdown", brief.encode())
    full_hash = _download(page, "下载完整证据 Markdown", report["markdown"].encode())
    page.get_by_role("button", name="查看动作趋势与原组", exact=True).click()
    expect(page.locator(f'[data-hz-report-id="{identity}"][data-hz-report-panel="肌群与动作"]')).to_have_count(1)
    expected = []
    for exercise in (BENCH, INCLINE):
        track, = [track for track in summary["track_facts"].values() if track["exercise_id"] == exercise]
        card = page.get_by_test_id("stExpander").filter(has=page.get_by_text(track["label"], exact=True))
        expect(card).to_have_count(1)
        card.get_by_text(track["label"], exact=True).click()
        point = tracks[exercise]["originals"][-1]
        link = card.get_by_role("link", name=f"打开 {point['date']} 原组", exact=True)
        expect(link).to_be_visible()
        url = link.get_attribute("href")
        assert url
        assert f"[{track['label']}](?{urlsplit(url).query})" in brief
        _open_original(context, base, url, identity, track["series_id"], point)
        expected.append({"exercise": exercise, "record_id": point["record_id"], "revision": point["revision"]})
    return {"brief_sha256": brief_hash, "full_sha256": full_hash, "opened_originals": expected}


def check_browser(folder, output, report, tracks, baseline_receipt, chromium):
    from coach_summary_browser import _expect_body_pair
    from muscle_judgment_browser import _ledger
    from phase4_reaudit_browser import open_report
    from playwright.sync_api import expect, sync_playwright
    from strength_workbench_browser_check import isolated_app

    identity = report["report_id"]
    old_details = json.loads(baseline_receipt.read_text())
    assert tracks == old_details["tracks"]
    before_id = old_details["id"]
    new_evidence = revise_inputs(folder, report, tracks)
    database = folder / ".local/healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        before = load_report(repo, before_id)
        assert before["coach_summary"]["version"] == "coach-summary-4"
        old_brief = summary_markdown(before["coach_summary"], before_id).encode()
        old_full = before["markdown"].encode()
        assert hashlib.sha256(old_brief).hexdigest() == old_details["files"]["brief_sha256"]
        assert hashlib.sha256(old_full).hexdigest() == old_details["files"]["full_sha256"]
    ledger = _ledger(database)
    result = {"synthetic": True, "same_source_originals": True, "report_id": identity,
              "historical_reopen": {"old_report_id": before_id, **old_details["files"], **new_evidence}, "viewports": {}}
    from healthzip.workflows.coach_summary import body_navigation

    paired = body_navigation(report["coach_summary"])["coach_sleep"]
    assert paired
    with patch.dict("os.environ", {"HEALTHZIP_AI_API_KEY": "", "HEALTHZIP_AI_BASE_URL": "", "HEALTHZIP_AI_MODEL": "",
                                    "NO_PROXY": "127.0.0.1,localhost,::1", "no_proxy": "127.0.0.1,localhost,::1"}):
        assert AIConfig.from_env() is None
        with isolated_app(ROOT, folder) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chromium, headless=True,
                                                  args=["--no-sandbox", "--disable-dev-shm-usage"])
            for width, height in ((390, 844), (1440, 900)):
                with browser.new_context(viewport={"width": width, "height": height}, accept_downloads=True) as context:
                    page = context.new_page()
                    open_report(page, base, {"id": identity})
                    visible = _check_cutoff_and_finding(page, report)
                    page.screenshot(path=output / f"core-after-{width}.png")
                    verified = _check_observation_and_details(context, page, base, report, tracks)
                    open_report(page, base, {"id": identity})
                    page.get_by_role("button", name="查看身体记录与配对", exact=True).click()
                    _expect_body_pair(page, identity)
                    expect(page.locator(f"[class*='st-key-sleep_strength_session'][class*='{paired}']")).to_be_visible()
                    result["viewports"][f"{width}x{height}"] = {**visible, **verified, "four_sleep_nights_opened": True,
                                                               "body_pair_fact_id": paired}
                    if width == 1440:
                        with context.new_page() as historical:
                            open_report(historical, base, {"id": before_id})
                            expect(historical.get_by_text("胸大肌整体暂难判断是进步、持平还是退步", exact=True)).to_be_visible()
                            _download(historical, "下载简报 Markdown", old_brief)
                            _download(historical, "下载完整证据 Markdown", old_full)
                        with context.new_page() as updated:
                            open_report(updated, base, {"id": new_evidence["new_report_id"]})
                            expect(updated.get_by_text("上次关注的更新", exact=True)).to_be_visible()
                            update = new_evidence["observation_update"]
                            for text in [update["overview"], *update["actions"]]:
                                expect(updated.get_by_text(text, exact=True)).to_be_visible()
                            with closing(Repository(database)) as repo:
                                latest = load_report(repo, new_evidence["new_report_id"])
                            updated_brief = summary_markdown(latest["coach_summary"], latest["report_id"]).encode()
                            assert all(text.encode() in updated_brief for text in [update["overview"], *update["actions"]])
                            _download(updated, "下载简报 Markdown", updated_brief)
            result["chromium"] = browser.version
            browser.close()
    assert _ledger(database) == ledger
    result["ledger_unchanged_by_reads"] = True
    (output / "browser-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stage", choices=("before", "after"), required=True)
    parser.add_argument("--scenario", choices=("core", "last-only", "missing"), default="core")
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--baseline-receipt", type=Path)
    parser.add_argument("--chromium", type=Path)
    args = parser.parse_args()
    report, tracks = write_report(args.folder, args.output, args.stage, args.scenario, seed=args.seed)
    if args.baseline_receipt:
        check_browser(args.folder, args.output, report, tracks, args.baseline_receipt, args.chromium)
