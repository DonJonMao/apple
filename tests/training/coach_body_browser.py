"""Compare body evidence on identical, synthetic four-session training facts."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from healthzip.ai.client import AIConfig
from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.state_log import save_state
from healthzip.workflows.coach_summary import (
    body_sections,
    next_observation_lines,
    original_group_link,
    summary_markdown,
)
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from tests.integration.test_report_body_redesign import _at, _history
from tests.integration.test_v171_training_associations import (
    RHR,
    RMSSD,
    SDNN,
    SPO2,
    WEIGHT,
    insert,
    sample,
)
from tests.muscle_judgment_fixture import BENCH, CHEST, _session
from tests.sleep_strength_fixture import import_sleep
from tests.training.coach_month_browser import (
    CUTOFF,
    DAYS,
    _download,
    _open_original,
    month_report,
    seed_report_inputs,
)

ROOT = Path(__file__).resolve().parents[2]
VARIANTS = ("shorter-sleep-and-physiology", "same-sleep-and-physiology", "same-sleep-and-usual-physiology",
            "sleep-only", "late-physiology", "missing")
PAIRED = frozenset(VARIANTS[:3])
PHYSIOLOGY = {
    RHR: ((58, 66, 58, 58), "bpm"),
    SDNN: ((58, 38, 58, 58), "ms"),
    RMSSD: ((58, 59, 58, 58), "ms"),
}
VERIFIABLE = ("resting_heart_rate_bpm", "hrv_sdnn_ms")
SOURCE_FILES = ("src/healthzip/workflows/coach_body.py", "src/healthzip/workflows/coach_summary.py",
                "src/healthzip/workflows/period_report.py", "src/healthzip/workflows/report_body.py",
                "src/healthzip/ui/coach_summary.py")


class _SurveyClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat("2026-12-04T08:15:00+08:00").astimezone(tz)


def _seed_training_only(folder):
    def add_training(repo, day, values, **kwargs):
        return _session(repo, day, values, **{**kwargs, "sleep_minutes": None})

    with patch("tests.training.coach_month_browser._session", new=add_training):
        seed_report_inputs(folder, "core")


def _add_body_inputs(folder, variant):
    with closing(Repository(folder / ".local/healthzip.sqlite3")) as repo:
        if variant.startswith(("shorter-sleep", "same-sleep")) or variant == "sleep-only":
            for day in DAYS:
                minutes = 350 if variant.startswith("shorter-sleep") and day == DAYS[1] else 450
                import_sleep(repo, datetime.fromisoformat(_at(day, "18:00:00")), minutes)
        if variant in PAIRED:
            for metric, (values, unit) in PHYSIOLOGY.items():
                _history(repo, metric, unit)
                if variant == "same-sleep-and-usual-physiology":
                    values = (58, 59, 58, 58)
                for day, value in zip(DAYS, values, strict=True):
                    insert(repo, [sample(metric, f"coach-body-{metric}-{day}", _at(day), value, unit)],
                           available=_at(day, "08:00:00"))
            insert(repo, [sample(WEIGHT, "coach-body-mass", _at(DAYS[1]), 73.8, "kg", scale_id="synthetic-73"),
                          sample(SPO2, "coach-body-spo2", _at(DAYS[1]), 97, "%")],
                   available=_at(DAYS[1], "08:00:00"))
            with patch("healthzip.state_log.datetime", _SurveyClock):
                state = save_state(repo, observed_at=_at(DAYS[1]), fatigue=3, soreness=1, event_id="coach-body-survey")
            # The synthetic revision arrival is independent of today's SQLite trigger clock.
            repo.conn.execute("UPDATE source_revision SET available_at=? WHERE table_name='subjective_log' AND record_id=?",
                              (_at(DAYS[1], "08:15:00"), state))
            repo.conn.commit()
        if variant == "late-physiology":
            _history(repo)
            insert(repo, [sample(RHR, "coach-body-rhr-late", _at(DAYS[1]), 66, "bpm")],
                   available=_at(DAYS[1], "20:00:00"))


def _fresh_variants(folder, reused):
    initial = folder / "training"
    if reused is None:
        _seed_training_only(initial)
    for name in VARIANTS:
        destination = folder / name
        source = reused / name if reused else initial
        shutil.copytree(source / ".local", destination / ".local")
        if reused is None:
            _add_body_inputs(destination, name)
        yield name, destination


def _body_evidence(repo, report):
    multi = read_multi_period(repo, report, fields=("raw_body_records", "raw_subjective_records"))
    zone = ZoneInfo("Asia/Shanghai")
    measurements = {row["canonical_type"] for row in multi["raw_body_records"]
                    if (at := row.get("event_end") or row.get("end_utc") or row.get("measured_at"))
                    and instant(at).astimezone(zone).date().isoformat() in DAYS}
    observed = {str(row["id"]): {"fatigue": row["fatigue"], "soreness": row["soreness"]}
                for row in multi["raw_subjective_records"]}
    entry = read_muscle_judgment(repo, report, CHEST)
    matched = {}
    for fact in entry["body_observations"]:
        pairs = {row["pair_id"]: row for row in fact["pairs"] if row["exercise_id"] == BENCH}
        if fact["metric"] != "subjective_fatigue" and any(
                row["date"] in DAYS and row["source_revisions"] for row in pairs.values()):
            measurements.add(fact["metric"])
        for item in fact["supporting"]:
            pair = [pairs.get(item[edge]) for edge in ("previous", "current")]
            if all(pair) and pair[0]["outcome"] > pair[1]["outcome"]:
                metric = fact["metric"]
                fields = ("date", "timing", "value", "outcome", "record_ref", "revision", "source_record_refs", "source_revisions")
                matched[metric] = {"fact_id": fact["fact_id"], "pairs": [{key: row[key] for key in fields} for row in pair]}
    return {"measurements": sorted(measurements), "self_reports": observed, "original_bound_decreases": matched,
            "selected_by_controlled_model": [fact["metric"] for fact in entry.get("body_relationships", ())]}


def _verify_inputs(variant, summary, evidence):
    coverage = summary["body_state"]["metrics"]
    if variant in PAIRED:
        if variant == "same-sleep-and-usual-physiology":
            assert all(coverage[metric]["reference_status"] == "all_linked_values_within_range"
                       for metric in VERIFIABLE)
            assert not evidence["original_bound_decreases"]
        else:
            assert set(VERIFIABLE) <= set(evidence["original_bound_decreases"])
            for metric, numbers in zip(VERIFIABLE, ((58, 66), (58, 38)), strict=True):
                first, later = evidence["original_bound_decreases"][metric]["pairs"]
                assert (first["outcome"], later["outcome"]) == (11, 8)
                assert (first["value"], later["value"]) == numbers
                assert all(row["timing"] == "before_training" and row["source_revisions"] and row["revision"]
                           for row in (first, later))
        assert coverage["hrv_rmssd_ms"]["reference_status"] == "all_linked_values_within_range"
        assert {"body_mass_kg", "oxygen_saturation_fraction"} <= set(evidence["measurements"])
        assert any(row["fatigue"] == 3 and row["soreness"] == 1 for row in evidence["self_reports"].values())
    if variant == "late-physiology":
        assert coverage["resting_heart_rate_bpm"]["status"] == "unpairable"
        assert "timing" in coverage["resting_heart_rate_bpm"]["reasons"]
        assert not evidence["original_bound_decreases"]
    if variant == "missing":
        assert summary["body_state"]["status"] == "missing"
        assert not evidence["measurements"] and not evidence["self_reports"]


def _browser_reading(summary):
    keys = ("metric", "status", "statement", "fact_id", "covered_metrics", "related_fact_id")
    return [{"heading": heading, "readings": [{key: row[key] for key in keys if key in row} for row in readings]}
            for heading, readings in body_sections(summary) if readings]


def _verify_v6(results):
    mixed = results["shorter-sleep-and-physiology"]
    headline = mixed["body"][0]["readings"]
    lead = headline[0]
    assert lead["metric"] == VERIFIABLE[0] and "58→66" in lead["statement"] and "11→8" in lead["statement"]
    assert any((row.get("metric") == VERIFIABLE[1] or VERIFIABLE[1] in row.get("covered_metrics", ()))
               and "58→38" in row["statement"] for row in headline)
    coverage, = [row["statement"] for row in headline if row.get("status") == "coverage"]
    assert "HRV（RMSSD）" in coverage and "在个人范围" in coverage
    assert "疲劳自评" in coverage and "配对不足" in coverage
    assert "原因仍未确定" in coverage
    measurements = mixed["body_state"]["metrics"]
    assert measurements["subjective_fatigue"]["record_count"] == 1
    assert measurements["subjective_fatigue"]["status"] == "unpairable"
    assert measurements["body_mass_kg"]["status"] == "background_only"
    assert measurements["oxygen_saturation_fraction"]["record_count"] == 1
    assert measurements["soreness"]["status"] == "recorded_unpaired"
    middle = results["same-sleep-and-usual-physiology"]["body"][0]["readings"][0]
    assert "静息心率" in middle["statement"] and "个人范围" in middle["statement"]
    assert middle["status"] == "comparable_no_match"
    assert any("静息心率" in row["statement"] and "缺记录" in row["statement"]
               for row in results["sleep-only"]["body"][0]["readings"])
    for scenario in results.values():
        practice = scenario["practice"]
        assert practice["title"] == "下次怎么练"
        lines = practice["lines"]
        assert all(label in lines[0] for label in ("杠铃平板卧推", "上斜哑铃卧推", "原第 1 组", "各是 6 次"))
        assert any("歇了多久" in line for line in lines)


def _verify_same_inputs(before, after):
    assert before["training_originals"] == after["training_originals"]
    for name, old in before["scenarios"].items():
        new = after["scenarios"][name]
        for field in ("measurements", "self_reports", "signed_training_action"):
            assert old[field] == new[field], (name, field)
        assert {metric: row["pairs"] for metric, row in old["original_bound_decreases"].items()} == {
            metric: row["pairs"] for metric, row in new["original_bound_decreases"].items()}


def generate_all(folder, output, version, *, reuse=None):
    results, training = {}, None
    output.mkdir(parents=True, exist_ok=True)
    for name, variant in _fresh_variants(folder, reuse):
        report, entry, tracks, calls = month_report(variant, version, "core")
        summary = report["coach_summary"]
        assert summary["version"] == version
        if training is None:
            training = tracks
        assert tracks == training
        with closing(Repository(variant / ".local/healthzip.sqlite3")) as repo:
            evidence = _body_evidence(repo, report)
        _verify_inputs(name, summary, evidence)
        brief = summary_markdown(summary, report["report_id"]).encode()
        full = report["markdown"].encode()
        if name in ("shorter-sleep-and-physiology", "sleep-only"):
            (output / f"{name}-brief.md").write_bytes(brief)
            (output / f"{name}-full.md").write_bytes(full)
        title, lines = next_observation_lines(summary)
        results[name] = {"report_id": report["report_id"], "report_version": report["version"],
                         "body": _browser_reading(summary), "body_state": summary["body_state"],
                         "practice": {"title": title, "lines": lines},
                         "signed_training_action": entry["next_step"]["exercise"]["exercise_id"],
                         "controlled_calls": calls, **evidence,
                         "downloads": {"brief_sha256": hashlib.sha256(brief).hexdigest(),
                                       "full_sha256": hashlib.sha256(full).hexdigest()}}
    if version == "coach-summary-5":
        mixed = results["shorter-sleep-and-physiology"]["body"][0]["readings"]
        assert [row["metric"] for row in mixed][:3] == ["sleep", "resting_heart_rate_bpm", "hrv_sdnn_ms"]
        assert "hrv_rmssd_ms" not in {row["metric"] for row in mixed}
        assert results["sleep-only"]["body"][0]["readings"][0]["metric"] == "sleep"
        usual = results["same-sleep-and-usual-physiology"]["body"][0]["readings"]
        assert [row["metric"] for row in usual] == ["sleep"]
    else:
        _verify_v6(results)
    hashes = {relative: hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() for relative in SOURCE_FILES}
    receipt = {"synthetic": True, "summary_version": version, "cutoff": CUTOFF, "training_originals": training,
               "source_hashes": hashes, "scenarios": results}
    (output / "report-result.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def _check_browser_summary(page, scenario, brief):
    from playwright.sync_api import expect

    main = page.get_by_test_id("stMain")
    title = main.get_by_text("身体线索", exact=True)
    expect(title).to_be_visible()
    title.evaluate("(node) => node.scrollIntoView({block: 'start'})")
    body = scenario["body"][0]["readings"]
    first = main.get_by_text(body[0]["statement"], exact=True)
    expect(first).to_be_in_viewport(ratio=1)
    for reading in body:
        expect(main.get_by_text(reading["statement"], exact=True)).to_be_visible()
        assert reading["statement"] in brief
    practice = scenario["practice"]
    expect(main.get_by_text(practice["title"], exact=True)).to_be_visible()
    for line in practice["lines"]:
        expect(main.get_by_text(line, exact=True)).to_be_visible()
        assert line in brief
    dimensions = main.evaluate("(node) => [node.clientWidth, node.scrollWidth]")
    assert dimensions[1] <= dimensions[0] + 1


def _check_body_details(page, report, scenario):
    from playwright.sync_api import expect

    identity = report["report_id"]
    page.get_by_role("button", name="查看身体记录与配对", exact=True).click()
    expect(page.locator(f'[data-hz-report-id="{identity}"][data-hz-report-panel="身体"]')).to_have_count(1)
    title = page.get_by_text("核对各项身体数据", exact=True)
    title.click()
    metrics = scenario["body_state"]["metrics"]
    inventory = page.get_by_test_id("stExpander").filter(has=title)
    for row in metrics.values():
        expect(inventory.get_by_text(f"{row['label']} · ", exact=False)).to_be_visible()
    summary = report["coach_summary"]
    for metric in VERIFIABLE:
        identity = scenario["original_bound_decreases"][metric]["fact_id"]
        found = next(row for row in [*summary["body"], *summary["body_details"]] if row.get("fact_id") == identity)
        expect(page.get_by_text(found["statement"], exact=True)).to_be_visible()
    return [row["label"] for row in metrics.values()]


def check_chromium(folder, output, receipt, baseline_results, chromium):
    from muscle_judgment_browser import _ledger
    from phase4_reaudit_browser import open_report
    from playwright.sync_api import expect, sync_playwright
    from strength_workbench_browser_check import isolated_app

    name = "shorter-sleep-and-physiology"
    case = receipt["scenarios"][name]
    old_case = baseline_results["scenarios"][name]
    work = folder / name
    database = work / ".local/healthzip.sqlite3"
    with closing(Repository(database)) as repo:
        report = load_report(repo, case["report_id"])
        old = load_report(repo, old_case["report_id"])
    brief = summary_markdown(report["coach_summary"], case["report_id"])
    old_brief = summary_markdown(old["coach_summary"], old_case["report_id"]).encode()
    assert hashlib.sha256(old_brief).hexdigest() == old_case["downloads"]["brief_sha256"]
    assert hashlib.sha256(old["markdown"].encode()).hexdigest() == old_case["downloads"]["full_sha256"]
    before = _ledger(database)
    result = {"synthetic": True, "viewports": {}, "new_report": case["report_id"], "old_report": old_case["report_id"]}

    with patch.dict("os.environ", {"HEALTHZIP_AI_API_KEY": "", "HEALTHZIP_AI_BASE_URL": "", "HEALTHZIP_AI_MODEL": "",
                                    "NO_PROXY": "127.0.0.1,localhost,::1", "no_proxy": "127.0.0.1,localhost,::1"}):
        assert AIConfig.from_env() is None
        with isolated_app(ROOT, work) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chromium, headless=True,
                                                  args=["--no-sandbox", "--disable-dev-shm-usage"])
            for width, height in ((390, 844), (1440, 900)):
                with browser.new_context(viewport={"width": width, "height": height}, accept_downloads=True) as context:
                    page = context.new_page()
                    open_report(page, base, {"id": case["report_id"]})
                    _check_browser_summary(page, case, brief)
                    page.screenshot(path=output / f"body-overview-{width}.png")
                    downloads = {
                        "brief_sha256": _download(page, "下载简报 Markdown", brief.encode()),
                        "full_sha256": _download(page, "下载完整证据 Markdown", report["markdown"].encode()),
                    }
                    assert downloads == case["downloads"]
                    original = receipt["training_originals"][BENCH]["originals"][-1]
                    series = receipt["training_originals"][BENCH]["series_id"]
                    link = original_group_link(case["report_id"], series, original)
                    assert link in brief
                    _open_original(context, base, link, case["report_id"], series, original)
                    labels = _check_body_details(page, report, case)
                    result["viewports"][f"{width}x{height}"] = {"body_metric_labels": labels, "downloads": downloads,
                                                               "original_record_id": original["record_id"],
                                                               "original_revision": original["revision"]}
                    if width == 1440:
                        with context.new_page() as archived:
                            open_report(archived, base, {"id": old_case["report_id"]})
                            previous = old_case["body"][0]["readings"][0]["statement"]
                            expect(archived.get_by_text(previous, exact=True)).to_be_visible()
                            _download(archived, "下载简报 Markdown", old_brief)
                            _download(archived, "下载完整证据 Markdown", old["markdown"].encode())
                        result["archived_v5_downloads_byte_exact"] = True
            result["chromium"] = browser.version
            browser.close()
    assert _ledger(database) == before
    result["ledger_unchanged_by_reads"] = True
    (output / "browser-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--reuse", type=Path)
    parser.add_argument("--baseline-results", type=Path)
    parser.add_argument("--chromium", type=Path)
    args = parser.parse_args()
    receipt = generate_all(args.folder, args.output, args.version, reuse=args.reuse)
    if args.baseline_results:
        before = json.loads(args.baseline_results.read_text())
        _verify_same_inputs(before, receipt)
        if args.chromium:
            check_chromium(args.folder, args.output, receipt, before, args.chromium)
