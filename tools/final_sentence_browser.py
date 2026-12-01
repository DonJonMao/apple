"""F2: real reviewed bindings, queued reports, exact source sentences/downloads."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/training"), str(ROOT / "tools")]
from product_repair_report_browser import choose, settled  # noqa: E402
from strength_workbench_browser_check import isolated_app  # noqa: E402

from healthzip.db.repository import Repository  # noqa: E402
from healthzip.knowledge import KnowledgeWorkbench, topics  # noqa: E402
from healthzip.workflows.period_report import load_report  # noqa: E402
from tests.knowledge.test_final_sentence_bindings import CONDITION, NEEDS, multi_target_source  # noqa: E402
from tests.knowledge.test_sleep_strength_receipt import scoped_claim  # noqa: E402
from tests.sleep_strength_fixture import make_sleep_strength  # noqa: E402


def source_hashes():
    files = [ROOT / "app.py", ROOT / "tools/final_sentence_browser.py",
             *sorted((ROOT / "src/healthzip").rglob("*.py")),
             ROOT / "src/healthzip/ui/strength_component/workbench.js"]
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}


def wrapper(folder, cutoff):
    root = folder / "wrapper"
    root.mkdir()
    (root / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (root / ".streamlit").symlink_to(ROOT / ".streamlit", target_is_directory=True)
    source = "import runpy,importlib\nimport pandas\nimport streamlit as st\nfrom datetime import datetime\n"
    source += ("class FixedClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        f"  value=datetime.fromisoformat({cutoff!r})\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n")
    source += ("for name in ('healthzip.analytics.workspaces','healthzip.analytics.workspace_summary'):\n"
        " importlib.import_module(name).datetime=FixedClock\n"
        "import healthzip.knowledge as knowledge\n"
        "if not hasattr(knowledge,'_f2_original_workbench'):\n"
        " knowledge._f2_original_workbench=knowledge.KnowledgeWorkbench\n"
        "def synthetic_workbench(*args,**kwargs):\n"
        " kwargs['environment_kind']='synthetic_test'\n"
        " return knowledge._f2_original_workbench(*args,**kwargs)\n"
        "knowledge.KnowledgeWorkbench=synthetic_workbench\n")
    source += f"runpy.run_path({str(ROOT / 'app.py')!r},run_name='__main__')\n"
    (root / "app.py").write_text(source)
    return root


def expected_rows(primary_span, opposite_span=None):
    rows = []
    for index, relation in enumerate(("supports", "refutes", "qualifies")):
        proposition = topics.ANSWER_NEEDS[NEEDS[index]]["target_claim"]["proposition"]
        label = {"supports": "来源支持命题", "refutes": "来源反驳命题", "qualifies": "来源限定命题"}[relation]
        text = label + "“" + proposition + "”；完整覆盖"
        if relation == "qualifies":
            text += "；限定条件：直接RIR记录条件=否"
        conflicted = opposite_span is not None and index == 0
        if conflicted:
            text += "；该命题在同一适用范围内存在相反证据，不能作单向判断"
        text += "。（出处：Synthetic original one-reviewed-source，Independent methods，第 4 页）"
        rows.append({"claim_id": "one-reviewed-source", "proposition": proposition,
            "relation": relation, "span_id": primary_span, "statement": text, "conflicted": conflicted,
            "required_context": CONDITION if relation == "qualifies" else {}})
    if opposite_span:
        proposition = topics.ANSWER_NEEDS[NEEDS[0]]["target_claim"]["proposition"]
        rows.append({"claim_id": "opposite-A", "proposition": proposition, "relation": "refutes",
            "span_id": opposite_span, "conflicted": True, "required_context": {},
            "statement": "来源反驳命题“" + proposition + "”；完整覆盖；该命题在同一适用范围内存在相反证据，不能作单向判断。（出处：Synthetic original opposite-A，Independent methods，第 4 页）"})
    return rows


def check_receipt(receipt, expected):
    statements = receipt["statements"]
    def keys(row):
        return row["claim_id"], row["target_claim"]["proposition"], row["relation"], row["citations"][0]["span_id"]
    actual = {keys(row): row for row in statements}
    assert len(actual) == len(statements) == len(expected)
    assert set(actual) == {(row["claim_id"], row["proposition"], row["relation"], row["span_id"]) for row in expected}
    for wanted in expected:
        row = actual[wanted["claim_id"], wanted["proposition"], wanted["relation"], wanted["span_id"]]
        assert row["statement"] == wanted["statement"]
        assert row["required_context"] == wanted["required_context"] and row["conflicted"] is wanted["conflicted"]
        assert row["answer_complete"] is True and row["target_coverage_complete"] is True
        assert row["citations"][0]["locator"]["page"] == 4
        assert row["citations"][0]["title"] == "Synthetic original " + wanted["claim_id"]
        judgment, = row["target_judgments"]
        assert judgment["target_claim"] == row["target_claim"] and judgment["relations"] == [wanted["relation"]]
    checks = {row["check"]: row for row in receipt["checks"]}
    assert checks["sleep_measurement"]["status"] == ("conflicting_evidence" if len(expected) == 4 else "supported_source_context")
    assert checks["research_exposure"]["status"] == "refuted_source_context"
    assert checks["target_outcome"]["status"] == "qualified_source_context"
    assert checks["personal_pairing"]["status"] == "described"
    assert receipt["personal_cause_allowed"] is receipt["numeric_training_decision_allowed"] is False
    for identity in {row["claim_id"] for row in expected}:
        contexts = [row for row in receipt["source_contexts"] if row["claim_id"] == identity]
        assert len(contexts) == 1 and contexts[0]["statement"] == "Synthetic applicable explanation " + identity + "."


def generate_and_check(browser, base, database, output, fields, *, stage, period, expected):
    context = browser.new_context(viewport={"width": 1440 if period == "week" else 390,
        "height": 1000 if period == "week" else 844}, accept_downloads=True)
    context.route("http**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
    page = context.new_page()
    label = stage + "-" + period
    try:
        page.goto(base + "/?workspace=review")
        page.get_by_role("button", name="生成当前周期复盘", exact=True).wait_for(timeout=90000)
        if period == "month":
            page.get_by_text("本月", exact=True).click()
            settled(page)
        page.get_by_role("button", name="生成当前周期复盘", exact=True).click()
        page.locator("[data-hz-report-id]").wait_for(state="attached", timeout=180000)
        settled(page)
        report_id = page.locator("[data-hz-report-id]").get_attribute("data-hz-report-id")
        with closing(Repository(database)) as repo:
            report = load_report(repo, report_id, include_details=True)
            signed = repo.one("SELECT markdown FROM joint_period_report WHERE report_id=?", (report_id,))[0].encode()
        receipt = report["sleep_strength_evidence"]["sleep_strength"]
        check_receipt(receipt, expected)
        visible = page.get_by_test_id("stMain").inner_text()
        for row in expected:
            assert visible.count(row["statement"]) == 1
            assert report["markdown"].count(row["statement"]) == 1
        for identity in {row["claim_id"] for row in expected}:
            explanation = "Synthetic applicable explanation " + identity + "."
            assert visible.count(explanation) == report["markdown"].count(explanation) == 1
        group = report["multi_period"]["sleep_strength"]["value"]["groups"][0]
        assert (group["paired_session_count"], group["distinct_sleep_nights"], group["median_difference"]) == (6, 6, -1)
        page.get_by_role("button", name=group["summary"], exact=True).click()
        settled(page)
        choose(page, "这条观察中的实际训练与睡眠", "2026-11-17")
        page.wait_for_function("expected=>document.querySelector('[data-hz-selected-session-id]')?.dataset.hzSelectedSessionId===expected",
            arg=str(fields["sessions"][4]))
        title = page.get_by_text("配对、排除、反例和科学依据核对", exact=True)
        details = title.locator("xpath=ancestor::details[1]")
        if not details.evaluate("element=>element.open"):
            title.click()
        basis = details.inner_text()
        for row in expected:
            assert basis.count(row["statement"]) == 1
        for identity in {row["claim_id"] for row in expected}:
            assert basis.count("Synthetic applicable explanation " + identity + ".") == 1
            assert "来源：Synthetic original " + identity + " · Independent methods · 第 4 页 · https://example.invalid/" + identity in basis
        expanded = page.get_by_test_id("stMain").inner_text()
        assert "30 kg × 10 次" in expanded and "RIR 2" in expanded
        with page.expect_download() as received:
            page.get_by_role("button", name="下载身体与力量联合报告", exact=True).click()
        downloaded = Path(received.value.path()).read_bytes()
        assert downloaded == signed == report["markdown"].encode()
        for row in expected:
            assert downloaded.count(row["statement"].encode()) == 1
        (output / (label + ".md")).write_bytes(downloaded)
        (output / (label + "-normal.txt")).write_text(visible)
        (output / (label + "-basis.txt")).write_text(basis)
        page.get_by_text(expected[-1]["statement"], exact=True).last.scroll_into_view_if_needed()
        page.screenshot(path=str(output / (label + ".png")))
        return {"stage": stage, "period": period, "report_id": report_id, "receipt": receipt,
            "expected_rows": expected, "selected_session_id": str(fields["sessions"][4]),
            "download_sha256": hashlib.sha256(downloaded).hexdigest(), "download_equals_signed": True,
            "normal_source_explanations_once": True, "basis_source_explanations_once": True, "completed": True}
    except BaseException:
        page.screenshot(path=str(output / (label + "-failure.png")), full_page=True)
        (output / (label + "-failure.txt")).write_text(page.get_by_test_id("stMain").inner_text())
        raise
    finally:
        context.close()


def run(browser, output, temp_root):
    before = source_hashes()
    folder = Path(tempfile.mkdtemp(prefix="sentence-synthetic-", dir=temp_root))
    database = folder / ".local/healthzip.sqlite3"
    database.parent.mkdir()
    fields = make_sleep_strength(database)
    library_root = folder / ".local/knowledge"
    with closing(KnowledgeWorkbench(library_root, environment_kind="synthetic_test")) as workbench:
        primary_span = multi_target_source(workbench)
    wrapper_root = wrapper(folder, fields["cutoff_time"])
    results = []
    with isolated_app(wrapper_root, folder) as base:
        expected = expected_rows(primary_span)
        for period in ("week", "month"):
            results.append(generate_and_check(browser, base, database, output, fields,
                stage="same-source", period=period, expected=expected))
        with closing(KnowledgeWorkbench(library_root, environment_kind="synthetic_test")) as workbench:
            opposite = scoped_claim(workbench, "opposite-A", [NEEDS[0]], "refutes")
        expected = expected_rows(primary_span, opposite)
        for period in ("week", "month"):
            results.append(generate_and_check(browser, base, database, output, fields,
                stage="opposed-A", period=period, expected=expected))
    with closing(Repository(database)) as repo:
        for case in results:
            original = (output / (case["stage"] + "-" + case["period"] + ".md")).read_bytes()
            assert load_report(repo, case["report_id"])["markdown"].encode() == original
    after = source_hashes()
    assert before == after, "Product source changed during browser acceptance; rerun after freeze"
    return {"synthetic_only": True, "environment_kind": "synthetic_test", "external_model_calls": 0,
        "runtime": str(folder), "launcher_cwd": str(Path.cwd()), "cases": results,
        "old_downloads_unchanged_after_new_opposition": True, "source_before": before, "source_after": after,
        "source_unchanged": True, "completed": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--temp-root", type=Path, required=True)
    parser.add_argument("--browser-executable", type=Path)
    args = parser.parse_args()
    if Path.cwd().resolve() == ROOT:
        raise ValueError("Run product acceptance from the isolated workspace")
    args.output.mkdir(parents=True, exist_ok=False)
    args.temp_root.mkdir(parents=True, exist_ok=True)
    # No configured private explanation service is used by this synthetic task.
    for name in list(os.environ):
        if name.startswith("HEALTHZIP_AI_"):
            os.environ.pop(name)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"],
            **({"executable_path": str(args.browser_executable)} if args.browser_executable else {}))
        try:
            receipt = run(browser, args.output.resolve(), args.temp_root.resolve())
            (args.output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
