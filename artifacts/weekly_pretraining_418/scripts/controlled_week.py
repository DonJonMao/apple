"""Run from repository root. Real app.py, temporary SQLite, M01 and licensed test methods.
The second phase waits for the first download before returning a software-generated
choice. No actual provider or budget ledger is used. Latency includes browser steps.
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path
from time import perf_counter, sleep


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(file, value):
    file.write_text(json.dumps(value, ensure_ascii=False, indent=2))


def config():
    from healthzip.ai.client import AIConfig

    return AIConfig(
        "http://127.0.0.1:9/v1",
        "software-controlled-not-real-model",
        "synthetic",
        timeout_seconds=120,
        muscle_judgment_selection=True,
    )


def transport(endpoint, cfg, wire, timeout):
    """Mirror monthly_offline_matrix._run for M01, including JSON Schema validation."""
    from jsonschema import Draft202012Validator

    from tests.muscle_judgment_selection_fixture import controlled_selection_response

    trace = Path("controlled.jsonl")
    with trace.open("a") as out:
        out.write(json.dumps({"event": "in_memory_call", "timeout_seconds": timeout}) + "\n")
    assert 0 < timeout <= 120 and cfg.model == "software-controlled-not-real-model"
    case = json.loads(wire["messages"][1]["content"])["case"]
    options = case["action_options"]
    declining = [
        ref
        for ref in case.get("focus_actions", ())
        if any(
            finding["trailing_decreases"] for finding in options[ref].get("monthly_findings", ())
        )
    ]
    action = min(declining, key=lambda ref: options[ref].get("position", 0), default=None)
    selection = controlled_selection_response(wire, direction="indeterminate", action=action)
    if action and selection["judgment_scope"] == "target_tasks":
        paired = [
            ref
            for ref, item in case["body_options"].items()
            if item.get("exercise") == options[action]["exercise"]
        ]
        if paired:
            selection["body_explanation"] = next(
                (
                    ref
                    for ref in paired
                    if case["body_options"][ref]["metric"] == "previous_main_sleep"
                ),
                paired[0],
            )
    schema = wire["response_format"]["json_schema"]["schema"]
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(selection)
    save(
        Path("selection.json"),
        {
            "case_sha256": digest(wire["messages"][1]["content"].encode()),
            "schema_valid": True,
            "response": selection,
        },
    )
    until = perf_counter() + min(timeout, 40)
    while not Path("first-download-verified").exists():
        assert perf_counter() < until
        sleep(0.025)
    with trace.open("a") as out:
        out.write(json.dumps({"event": "reply_after_verified_download"}) + "\n")
    return selection


def install():
    """Install the isolated transport once in the app process, across reruns."""
    import streamlit as st

    from healthzip.ai import muscle_judgment as model
    from healthzip.ai.client import AIConfig

    st.session_state.setdefault("health_explanation_network_consent", True)
    if getattr(model, "_offline_ui_installed", False):
        return

    def deny_connect(event, args):
        if event == "socket.connect":
            with Path("forbidden-socket.jsonl").open("a") as out:
                out.write("blocked\n")
            raise RuntimeError("outbound_sockets_disabled")

    sys.addaudithook(deny_connect)
    AIConfig.from_env = classmethod(lambda cls: None)
    model.MuscleJudgmentClient.from_env = classmethod(
        lambda cls: cls(config(), transport=transport)
    )
    model._offline_ui_installed = True


def browser_reading(browser, base, work, db, out, width, result):
    from monthly_reader_browser import geometry
    from monthly_report_v3_browser import connect_page, download_report, ledger, settled
    from playwright.sync_api import expect

    from healthzip.db.repository import Repository
    from healthzip.workflows.muscle_judgment_reading import headline, step_reading
    from healthzip.workflows.period_report import load_report
    from healthzip.workflows.report_objects import read_muscle_judgment
    from tests.muscle_judgment_fixture import CHEST

    context, page, errors = connect_page(browser, base, width=width)
    page.set_viewport_size({"width": width, "height": 844 if width == 390 else 900})
    trace = work / "controlled.jsonl"

    def persist():
        save(out / "receipt.json", result)

    def read(identity):
        with closing(Repository(db)) as repo:
            report = load_report(repo, identity)
            audit = json.loads(
                repo.one(
                    "SELECT payload_json FROM joint_period_report WHERE report_id=?", (identity,)
                )[0]
            )
            return report, audit["input_snapshot"], read_muscle_judgment(repo, report, CHEST)

    def compare_brief(report):
        brief = report["multi_period"]["observation_summary"]["brief"]
        for name, text in brief.items():
            assert page.locator(f'[data-hz-brief="{name}"]').inner_text() == text
            assert text in report["markdown"]
        return brief

    try:
        page.goto(base + "/?workspace=review&report_mode=week")
        generate = page.get_by_role("button", name="生成当前周期复盘", exact=True)
        generate.wait_for(timeout=90000)
        settled(page)
        field = page.get_by_test_id("stDateInput").filter(has_text="报告周").locator("input")
        field.fill("2026-11-25")
        field.press("Tab")
        page.wait_for_timeout(500)
        settled(page)
        page.keyboard.press("Escape")
        page.get_by_text("2026-11-23 至 2026-11-29", exact=False).first.wait_for(timeout=6000)
        page.screenshot(path=out / "week-settings.png")
        page.get_by_role("combobox", name="本次建议参考的计划会话", exact=True).click()
        page.get_by_role("option", name="v3 已选择的下一次计划 · 2026-11-30", exact=True).click()
        settled(page)
        assert not trace.exists() and ledger(db)["joint_period_report"] == 0
        started = perf_counter()
        generate.click()
        preview = page.locator("[data-hz-fact-preview]")
        preview.wait_for(timeout=20000)
        result["fact_visible_seconds"] = perf_counter() - started
        fact_id = preview.get_attribute("data-hz-fact-preview")
        facts, snapshot, fact_judgment = read(fact_id)
        result.update(
            fact_id=fact_id, input_snapshot=snapshot, fact_judgment_status=fact_judgment["status"]
        )
        assert fact_judgment["status"] != "completed"
        brief = compare_brief(facts)
        assert ledger(db)["joint_period_report"] == 1
        result["preview_geometry"] = geometry(page)
        page.screenshot(path=out / "preview.png")
        with page.expect_download() as event:
            page.get_by_role("button", name="下载已保存的事实版", exact=True).click()
        event.value.save_as(out / "facts.md")
        raw = (out / "facts.md").read_bytes()
        assert raw == facts["markdown"].encode()
        result.update(fact_download_seconds=perf_counter() - started, fact_sha256=digest(raw))
        assert not page.locator("[data-hz-report-id]").count()
        persist()
        (work / "first-download-verified").touch()
        result["gate_released_seconds"] = perf_counter() - started
        marker = page.locator("[data-hz-report-id]").first
        marker.wait_for(state="attached", timeout=30000)
        result["final_visible_seconds"] = perf_counter() - started
        settled(page)
        final_id = marker.get_attribute("data-hz-report-id")
        final, final_snapshot, judgment = read(final_id)
        result.update(
            final_id=final_id,
            preceding_id=final.get("preceding_fact_report_id"),
            final_snapshot=final_snapshot,
            status=judgment["status"],
            reason=judgment.get("reason_code"),
        )
        persist()
        assert (
            final_id != fact_id and result["preceding_id"] == fact_id and snapshot == final_snapshot
        )
        assert read(fact_id)[0]["markdown"] == facts["markdown"]
        assert brief == compare_brief(final)
        result["final_geometry"] = geometry(page)
        page.screenshot(path=out / "final.png")
        assert judgment["status"] == "completed", result.get("reason")
        panel = page.get_by_text("综合解释与依据", exact=True)
        panel.click()
        heading = page.get_by_role("heading", name="部位表现研判", exact=True)
        heading.wait_for()
        heading.evaluate("e=>e.scrollIntoView({block:'start'})")
        summary = judgment["summary"]["text"]
        body = judgment["body_explanation"]["text"]
        expect(page.get_by_text(summary, exact=True)).to_be_visible()
        expect(page.get_by_text("身体解释 · " + body, exact=True)).to_be_visible()
        result["explanation_readable_seconds"] = perf_counter() - started
        result["after_gate_until_readable_seconds"] = (
            result["explanation_readable_seconds"] - result["gate_released_seconds"]
        )
        step = step_reading(judgment["next_step"])
        text = page.get_by_test_id("stMain").inner_text()
        result.update(
            headline=headline(judgment), explanation=summary, body=body, action=step["exercise"]
        )
        lines = [result["headline"], summary, body, step["exercise"], step["condition"]]
        result["publication_text_matches"] = [
            {"page": line in text, "download": line in final["markdown"]} for line in lines
        ]
        page.screenshot(path=out / "explanation.png")
        page.get_by_text("身体解释 · " + body, exact=True).evaluate(
            "e=>e.scrollIntoView({block:'start'})"
        )
        page.screenshot(path=out / "explanation-body.png")
        (out / "explanation.txt").write_text(text)
        persist()
        audit = judgment["audit"]
        assert audit["model_calls"] == 1 and audit["report_repairs_used"] == 0
        assert audit["attempts"][0]["publication_valid"] and len(audit["attempts"]) == 1
        assert "10→8" in brief["finding"] and "今天的计划" in brief["action"]
        assert "2026-11-23" in facts["markdown"] and "2026-11-30" in facts["markdown"]
        result.update(
            in_memory_calls=1,
            repairs=0,
            publication_valid=True,
            request_bytes=audit["request_bytes"],
        )
        save(out / "controlled-choice.json", json.loads((work / "selection.json").read_text()))
        calls = trace.read_bytes()
        assert [json.loads(item)["event"] for item in calls.splitlines()] == [
            "in_memory_call",
            "reply_after_verified_download",
        ]
        initial = ledger(db)
        assert initial["joint_period_report"] == 2
        page.get_by_role("button", name="读取研判依据", exact=True).click()
        expect(page.get_by_text("依据哪些训练", exact=True)).to_be_visible()
        settled(page)
        anchor = judgment["personal_refs"][judgment["next_step"]["baseline_record_ref"]]
        expect(page.locator(f'[data-hz-judgment-record="{anchor["id"]}"]')).to_have_count(1)
        result["anchor"] = {
            k: anchor.get(k) for k in ("id", "date", "revision", "exercise_id", "value")
        }
        page.get_by_text("依据哪些训练", exact=True).scroll_into_view_if_needed()
        page.screenshot(path=out / "references.png")
        result["final_download"] = download_report(page, final["markdown"], out / "explained.md")
        result["history"] = []
        for name, report in [("facts", facts), ("explained", final)]:
            identity = report["report_id"]
            page.goto(base + "/?workspace=review&report=" + identity)
            expect(page.locator(f'[data-hz-report-id="{identity}"]').first).to_be_attached()
            settled(page)
            assert compare_brief(report) == brief
            page.screenshot(path=out / (name + "-history.png"))
            download = download_report(page, report["markdown"], out / (name + "-history.md"))
            page.reload()
            expect(page.locator(f'[data-hz-report-id="{identity}"]').first).to_be_attached()
            settled(page)
            if name == "explained":
                panel.click()
                expect(page.get_by_text(summary, exact=True)).to_be_visible()
                result["same_headline_reopened"] = (
                    result["headline"] in page.get_by_test_id("stMain").inner_text()
                )
                expect(page.get_by_text("身体解释 · " + body, exact=True)).to_be_visible()
            assert trace.read_bytes() == calls and ledger(db) == initial
            assert (
                page.locator("[data-hz-review-model-calls]").get_attribute(
                    "data-hz-review-model-calls"
                )
                == "0"
            )
            result["history"].append(
                {"id": identity, "download": download, "refresh": True, "new_calls": 0}
            )
        assert not errors and not (work / "forbidden-socket.jsonl").exists()
        result.update(errors=errors, read_only_ledger=initial, outbound_socket_attempts=0)
        assert result["same_headline_reopened"] and all(
            v["page"] and v["download"] for v in result["publication_text_matches"]
        )
        result["completed"] = True
        persist()
    except Exception as exc:
        result["failure_kind"] = type(exc).__name__
        result["socket_attempts_blocked"] = (work / "forbidden-socket.jsonl").exists()
        result["controlled_events"] = (
            [json.loads(row)["event"] for row in trace.read_bytes().splitlines()]
            if trace.exists()
            else []
        )
        persist()
        page.screenshot(path=out / "failure.png")
        raise
    finally:
        (work / "first-download-verified").touch(exist_ok=True)
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--sources",
        type=Path,
        required=True,
        help="Isolated licensed public text fixture directory",
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    for key in list(os.environ):
        if key.startswith(("HEALTHZIP_AI_", "HEALTHZIP_DB")):
            del os.environ[key]
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    root = Path.cwd().resolve()
    sys.path[:0] = [str(root / "src"), str(root), str(root / "tools")]
    from monthly_report_v3_browser import browser_launch, isolated_app, wrapper
    from playwright.sync_api import sync_playwright

    from healthzip.ai.muscle_judgment import MuscleJudgmentClient
    from healthzip.db.repository import Repository
    from tests.monthly_report_v3_fixture import CUTOFF, seed_monthly_v3
    from tools.monthly_offline_matrix import _seed

    with sync_playwright() as playwright:
        browser = browser_launch(playwright)
        for width in (390, 1440):
            out = args.out / str(width)
            out.mkdir()
            result = {
                "synthetic_only": True,
                "mode": "software_controlled_no_real_model",
                "case": "week_of_2026-11-23_with_plan",
                "driver_sha256": digest(Path(__file__).read_bytes()),
                "source_sha256": {
                    name: digest((root / "src" / "healthzip" / name).read_bytes())
                    for name in (
                        "ui/muscle_judgment.py",
                        "ui/report_observations.py",
                        "ui/report_jobs.py",
                        "workflows/report_objects.py",
                        "workflows/period_report.py",
                        "workflows/muscle_judgment_reading.py",
                    )
                },
                "knowledge": "licensed_public_fixture",
                "new_real_model_calls": 0,
                "new_real_budget_reservations": 0,
                "completed": False,
                "width": width,
                "chromium": browser.version,
                "measurement": "Elapsed from button click. A deliberate in-memory barrier waits for the facts download before returning a controlled selection. Includes rendering and expanding the explanation. No model latency is measured.",
            }
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                db = work / ".local/healthzip.sqlite3"
                with closing(Repository(db)) as repo:
                    seed_monthly_v3(repo, "M01")
                with ExitStack() as stack:
                    _seed(
                        stack,
                        db.parent / "knowledge",
                        MuscleJudgmentClient(config(), transport=transport).endpoint,
                        args.sources,
                    )
                script = wrapper(work, cutoff=CUTOFF, period="week")
                setup = f"import sys\nsys.path.insert(0,{str(root)!r})\nrunpy.run_path({str(Path(__file__).resolve())!r})['install']()\n"
                script.write_text(
                    script.read_text().replace("runpy.run_path(", setup + "runpy.run_path(", 1)
                )
                with isolated_app(root, work, script=script) as base:
                    browser_reading(browser, base, work, db, out, width, result)
                print(
                    width,
                    result["fact_visible_seconds"],
                    result["explanation_readable_seconds"],
                    result["status"],
                    flush=True,
                )
        browser.close()


if __name__ == "__main__":
    main()
